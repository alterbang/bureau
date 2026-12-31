"""Controlled update and restart of the Bureau service."""

import os
import plistlib
import re
import subprocess
import threading
import time
from pathlib import Path

from bureau.core.service_result import LocalizedError, LocalizedRuntimeError, localized_message
from service_updates import UpdatePreconditionError


class ServiceControlService:
    """Manages state, checks, and update/restart operations."""

    UPDATE_CACHE_SECONDS = 600
    LAUNCHD_LABEL = "io.github.alterbang.bureau"  # Also in deploy/macos/_service.sh.

    def __init__(
        self, *, directory, python_executable, logger, activity_error,
        instance_id, revision, platform_name, environment, process_exists,
        stop_process, inspect_repository, apply_update, run_command,
        run_process, thread_factory, timer_factory, process_ancestors=None,
        current_pid=None, clock=time.time, requirements_files=None,
    ):
        self.directory = Path(directory)
        self.python_executable = python_executable
        self.logger = logger
        self.activity_error = activity_error
        self.instance_id = instance_id
        self.revision = revision
        self.platform_name = platform_name
        self.environment = environment
        self.process_exists = process_exists
        self.stop_process = stop_process
        self.inspect_repository = inspect_repository
        self.apply_update = apply_update
        self.run_command = run_command
        self.requirements_files = requirements_files or (
            lambda: ["requirements.txt"]
        )
        self.run_process = run_process
        self.process_ancestors = process_ancestors or self._process_ancestors
        self.current_pid = os.getpid() if current_pid is None else current_pid
        self.thread_factory = thread_factory
        self.timer_factory = timer_factory
        self.clock = clock
        self.restart_lock = threading.RLock()
        self.update_check_lock = threading.Lock()
        self.update_cache = None
        self.update_state = {"phase": "idle", "message": ""}
        self.active_mutations = 0
        self._restarting = False

    @property
    def restarting(self):
        with self.restart_lock:
            return self._restarting

    @restarting.setter
    def restarting(self, value):
        with self.restart_lock:
            self._restarting = bool(value)

    @property
    def update_active(self):
        with self.restart_lock:
            return self.update_state["phase"] != "idle"

    def _process_ancestors(self):
        """Return the current PID and its ancestor PIDs on Windows."""
        import ctypes
        from ctypes import wintypes

        class ProcessEntry(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)
        parents = {}
        try:
            entry = ProcessEntry()
            entry.dwSize = ctypes.sizeof(ProcessEntry)
            found = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
            while found:
                parents[entry.th32ProcessID] = entry.th32ParentProcessID
                found = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snapshot)
        chain, pid = [], self.current_pid
        while pid and pid not in chain:
            chain.append(pid)
            pid = parents.get(pid)
        return chain

    def systemd_supervision_error(self):
        try:
            result = self.run_process(
                ["/usr/bin/systemctl", "show", "bureau.service",
                 "--property=MainPID,Restart"],
                capture_output=True, text=True, encoding="utf-8", timeout=5,
            )
        except (OSError, subprocess.SubprocessError):
            self.logger.exception("Impossibile verificare il servizio systemd")
            return localized_message("api.service.systemdCheckFailed"), 503
        properties = dict(
            line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
        )
        if (result.returncode != 0
                or properties.get("MainPID") != str(self.current_pid)
                or properties.get("Restart") not in {"always", "on-failure"}):
            self.logger.warning(
                "Riavvio non disponibile: supervisione systemd non verificata"
            )
            return localized_message("api.service.systemdSupervisorRequired"), 503
        return None

    def launchd_supervision_error(self):
        """Check that launchd runs this process and restarts it after a failure."""
        agent = (
            Path(self.environment.get("HOME") or Path.home())
            / "Library/LaunchAgents" / f"{self.LAUNCHD_LABEL}.plist"
        )
        try:
            result = self.run_process(
                ["/bin/launchctl", "print", f"gui/{os.getuid()}/{self.LAUNCHD_LABEL}"],
                capture_output=True, text=True, encoding="utf-8", timeout=5,
            )
            keep_alive = None
            if result.returncode == 0:
                with agent.open("rb") as file:
                    keep_alive = plistlib.load(file).get("KeepAlive")
        except (OSError, ValueError, plistlib.InvalidFileException, subprocess.SubprocessError):
            self.logger.exception("Impossibile verificare il servizio launchd")
            return localized_message("api.service.launchdCheckFailed"), 503
        pid = re.search(r"^\tpid = (\d+)$", result.stdout, re.MULTILINE)
        if (pid is None or pid.group(1) != str(self.current_pid)
                or keep_alive not in (True, {"SuccessfulExit": False})):
            self.logger.warning(
                "Riavvio non disponibile: supervisione launchd non verificata"
            )
            return localized_message("api.service.launchdSupervisorRequired"), 503
        return None

    def windows_supervision_error(self):
        """Verifica il lanciatore Windows indicato dall'ambiente."""
        try:
            supervisor_pid = int(self.environment.get("BUREAU_SUPERVISOR_PID", ""))
        except ValueError:
            return localized_message(
                "api.service.windowsSupervisorRequired",
            ), 503
        try:
            supervised = (
                supervisor_pid in self.process_ancestors()
                and self.process_exists(supervisor_pid)
            )
        except OSError:
            self.logger.exception("Impossibile verificare il lanciatore Windows")
            return localized_message("api.service.windowsSupervisorCheckFailed"), 503
        if not supervised:
            self.logger.warning(
                "Riavvio non disponibile: lanciatore Windows non verificato"
            )
            return localized_message("api.service.windowsSupervisorRequired"), 503
        return None

    def supervision_error(self):
        if self.platform_name == "windows":
            return self.windows_supervision_error()
        if self.platform_name == "launchd":
            return self.launchd_supervision_error()
        return self.systemd_supervision_error()

    def activity_or_supervision_error(self):
        return self.activity_error() or self.supervision_error()

    def schedule_restart(self):
        timer = self.timer_factory(1.5, self.stop_process, args=(1,))
        timer.daemon = True
        timer.start()

    def status_payload(self):
        with self.restart_lock:
            return {
                **(self.update_cache or {}),
                **self.update_state,
                "instance_id": self.instance_id,
                "revision": self.revision,
            }

    def check_for_updates(self, refresh=False):
        with self.restart_lock:
            if self._restarting or self.update_state["phase"] == "failed":
                return self.status_payload()
        with self.update_check_lock:
            with self.restart_lock:
                if self._restarting:
                    return self.status_payload()
            cached = self.update_cache
            if (refresh or cached is None
                    or self.clock() - cached["checked_at"] >= self.UPDATE_CACHE_SECONDS):
                try:
                    result = self.inspect_repository(self.directory)
                    self.update_cache = {**result, "checked_at": self.clock()}
                except RuntimeError as exc:
                    self.logger.warning("Verifica aggiornamenti Bureau fallita: %s", exc)
                    self.update_cache = {
                        "error": exc.message if isinstance(exc, LocalizedError) else str(exc),
                        "available": False,
                        "checked_at": self.clock(),
                    }
            return self.status_payload()

    def request_update(self, data):
        with self.restart_lock:
            if self._restarting or self.update_state["phase"] == "failed":
                return {
                    "error": localized_message("api.service.updateInProgress"),
                }, 409
            expected = self.update_cache
            confirmation = (
                "repository", "branch", "head", "release_id", "tag", "version", "target",
            )
            if (not expected or expected.get("error") or not expected.get("available")
                    or any(data.get(key) != expected.get(key) for key in confirmation)):
                return {
                    "error": localized_message("api.service.updateCheckAgain"),
                }, 409
            if expected["blocked"]:
                return {"error": expected["blocked"]}, 409
            error = self.activity_or_supervision_error()
            if error:
                message, status = error
                return {"error": message}, status
            self._restarting = True
            self.update_state = {
                **expected, "phase": "checking",
                "message": localized_message("service.update.phase.checking"),
            }
            worker = self.thread_factory(
                target=self.run_update, args=(dict(expected),), daemon=True,
            )
            try:
                worker.start()
            except RuntimeError:
                self._restarting = False
                self.update_state = {"phase": "idle", "message": ""}
                self.logger.exception("Impossibile avviare l'aggiornamento Bureau")
                return {
                    "error": localized_message("api.service.updateStartFailed"),
                }, 500
            return self.status_payload(), 202

    def run_update(self, expected):
        try:
            with self.update_check_lock:
                self.update_state = {
                    **self.update_state,
                    "phase": "pulling",
                    "message": localized_message("service.update.phase.pulling"),
                }
                self.apply_update(self.directory, expected)
                constraints_file = self.directory / "constraints.txt"
                if not constraints_file.is_file():
                    raise LocalizedRuntimeError("service.update.constraintsMissing")
                self.update_state = {
                    **self.update_state,
                    "phase": "dependencies",
                    "message": localized_message(
                        "service.update.phase.dependencies",
                    ),
                }
                requirement_files = self.requirements_files()
                if not requirement_files:
                    raise LocalizedRuntimeError("service.update.requirementsEmpty")
                requirement_paths = []
                for requirement_file in requirement_files:
                    path = (self.directory / requirement_file).resolve()
                    try:
                        path.relative_to(self.directory.resolve())
                    except ValueError as exc:
                        raise LocalizedRuntimeError("service.update.requirementsPath") from exc
                    if not path.is_file():
                        raise LocalizedRuntimeError(
                            "service.update.requirementsMissing", {"path": str(path)},
                        )
                    requirement_paths.extend(["-r", str(path)])
                self.run_command(
                    self.directory,
                    [self.python_executable, "-m", "pip", "install", "--no-input",
                     "--disable-pip-version-check", *requirement_paths,
                     "-c", str(constraints_file)],
                    600,
                )
            with self.restart_lock:
                self.update_state = {
                    **self.update_state,
                    "phase": "restarting",
                    "message": localized_message("service.update.phase.restarting"),
                }
                self.schedule_restart()
            self.logger.warning(
                "Bureau aggiornato al commit %s; riavvio richiesto", expected["target"]
            )
        except UpdatePreconditionError as exc:
            self.logger.warning(
                "Aggiornamento Bureau rifiutato prima delle modifiche: %s", exc
            )
            with self.restart_lock:
                self.update_state = {"phase": "idle", "message": ""}
                self.update_cache = {
                    "error": exc.message if isinstance(exc, LocalizedError) else str(exc),
                    "available": False, "checked_at": self.clock(),
                }
                self._restarting = False
        except (RuntimeError, OSError) as exc:
            self.logger.exception("Aggiornamento Bureau fallito")
            with self.restart_lock:
                self.update_state = {
                    **self.update_state,
                    "phase": "failed",
                    "error": localized_message(
                        "api.service.updateFailed",
                        {"detail": exc.message if isinstance(exc, LocalizedError) else str(exc)},
                    ),
                }
                self.update_cache = None
                self._restarting = False

    def request_restart(self):
        with self.restart_lock:
            if self._restarting:
                return {
                    "error": localized_message("api.service.restartInProgress"),
                }, 409
            activity_error = self.activity_error()
            if activity_error:
                message, status = activity_error
                return {"error": message}, status
            supervision_error = self.supervision_error()
            if supervision_error:
                message, status = supervision_error
                return {"error": message}, status
            self._restarting = True
            try:
                self.schedule_restart()
            except RuntimeError:
                self._restarting = False
                self.logger.exception("Impossibile programmare il riavvio")
                return {
                    "error": localized_message("api.service.restartScheduleFailed"),
                }, 500
            self.logger.warning("Riavvio del servizio richiesto da Bureau")
            return {"ok": True, "instance_id": self.instance_id}, 202
