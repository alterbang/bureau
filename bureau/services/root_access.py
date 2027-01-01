"""Timed root access for agents, based on the sudo credential cache."""

import os
import re
import subprocess
import sys
import threading
import time

from bureau.core.service_result import localized_message


SUDO = "/usr/bin/sudo"
UNIT_SECONDS = {"m": 60, "h": 3600, "d": 86400}
MAX_SECONDS = 30 * 86400
# Shorter than the default sudo timeout: 5 minutes upstream and on macOS.
REFRESH_SECONDS = 240


def boot_clock():
    """Monotonic time that also counts system suspension."""
    if sys.platform == "darwin":
        # No CLOCK_BOOTTIME on macOS, where CLOCK_MONOTONIC keeps counting during
        # sleep; time.monotonic() stops.
        return time.clock_gettime(time.CLOCK_MONOTONIC)
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def parse_duration(value):
    match = re.fullmatch(r"([0-9]{1,5})([mhd])", value) if isinstance(value, str) else None
    seconds = int(match[1]) * UNIT_SECONDS[match[2]] if match else 0
    return seconds if 0 < seconds <= MAX_SECONDS else None


class RootAccessService:
    """Keeps sudo credentials valid until a deadline, then revokes them.

    The window is only held in memory: if Bureau dies, sudo expires it.
    """

    def __init__(
        self, *, logger, available, run_process=subprocess.run,
        clock=boot_clock, thread_factory=threading.Thread,
    ):
        self.logger = logger
        self.available = available
        self.run_process = run_process
        self.clock = clock
        self.thread_factory = thread_factory
        self.lock = threading.Lock()
        self.deadline = None
        self.stop = None

    @classmethod
    def supported(cls, platform):
        return (platform in ("linux", "darwin") and os.geteuid() != 0
                and os.access(SUDO, os.X_OK))

    def _run(self, *command, password=None):
        source = {"input": f"{password}\n"} if password is not None else {
            "stdin": subprocess.DEVNULL,
        }
        return self.run_process(
            command, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=30, start_new_session=True,
            env={**os.environ, "LC_ALL": "C"}, **source,
        )

    def status(self, check_passwordless=False):
        deadline = self.deadline
        remaining = max(0, round(deadline - self.clock())) if deadline is not None else 0
        result = {
            "available": self.available, "confirmation": "password",
            "remaining_seconds": remaining,
        }
        if self.available and check_passwordless:
            try:
                # With a command, -k ignores the cache without clearing it.
                result["passwordless"] = self._run(
                    SUDO, "-n", "-k", "/usr/bin/true",
                ).returncode == 0
            except (OSError, subprocess.SubprocessError):
                self.logger.exception("Unable to check the sudo configuration")
                return {"error": localized_message("api.rootAccess.sudoFailed")}, 503
        return result, 200

    def open(self, data):
        if not self.available:
            return {"error": localized_message("api.rootAccess.unavailable")}, 409
        data = data if isinstance(data, dict) else {}
        seconds = parse_duration(data.get("duration"))
        if seconds is None:
            return {"error": localized_message("api.rootAccess.invalidDuration")}, 400
        password = data.get("password")
        if (not isinstance(password, str) or not 0 < len(password) <= 1024
                or re.search(r"[\x00\r\n]", password)):
            return {"error": localized_message("api.rootAccess.wrongPassword")}, 403
        with self.lock:
            try:
                return self._open(seconds, password)
            except (OSError, subprocess.SubprocessError):
                self.logger.exception("Unable to enable root access")
                return {"error": localized_message("api.rootAccess.sudoFailed")}, 503

    def _open(self, seconds, password):
        # sudo -v accepts any password while credentials are cached, and -k
        # verifies without caching: both steps are needed.
        for options in (("-k", "-S"), ("-S",)):
            result = self._run(SUDO, *options, "-p", "", "-v", password=password)
            if result.returncode:
                if "incorrect password" in result.stderr:
                    return {"error": localized_message("api.rootAccess.wrongPassword")}, 403
                self.logger.error("sudo refused root access: %s", result.stderr.strip())
                return {"error": localized_message("api.rootAccess.sudoFailed")}, 503
        # Agents run sudo from other processes: a cache tied to the parent
        # process would only be valid for Bureau itself.
        shared = self._run("/bin/sh", "-c", f"{SUDO} -n -v; exit $?")
        if shared.returncode:
            self._end()
            return {"error": localized_message("api.rootAccess.notShared")}, 409
        if self.stop is not None:
            self.stop.set()
        stop = threading.Event()
        deadline = self.clock() + seconds
        try:
            self.thread_factory(
                target=self._keep, args=(stop, deadline), daemon=True, name="bureau-root-access",
            ).start()
        except RuntimeError:
            self.logger.exception("Unable to monitor root access")
            self._end()
            return {"error": localized_message("api.rootAccess.sudoFailed")}, 503
        self.stop = stop
        self.deadline = deadline
        self.logger.warning("Root access enabled for %s seconds", seconds)
        return self.status()

    def _keep(self, stop, deadline):
        while not stop.wait(min(REFRESH_SECONDS, max(0, deadline - self.clock()))):
            with self.lock:
                if stop.is_set():
                    return
                if self.clock() < deadline:
                    try:
                        result = self._run(SUDO, "-n", "-v")
                        if result.returncode == 0:
                            continue
                        self.logger.warning(
                            "Root access lost before its deadline: %s", result.stderr.strip(),
                        )
                    except (OSError, subprocess.SubprocessError):
                        self.logger.exception("Unable to renew root access")
                self._end()
                return

    def _end(self):
        """Stop renewing and clear the sudo cache; return whether it succeeded."""
        if self.stop is not None:
            self.stop.set()
        self.stop = self.deadline = None
        try:
            result = self._run(SUDO, "-K")
        except (OSError, subprocess.SubprocessError):
            self.logger.exception("Unable to revoke root access")
            return False
        if result.returncode:
            self.logger.error("Unable to revoke root access: %s", result.stderr.strip())
            return False
        self.logger.warning("Root access revoked")
        return True

    def close(self):
        if not self.available:
            return {"error": localized_message("api.rootAccess.unavailable")}, 409
        with self.lock:
            if not self._end():
                return {"error": localized_message("api.rootAccess.revokeFailed")}, 503
        return self.status()

    def shutdown(self):
        with self.lock:
            if self.deadline is not None:
                self._end()
