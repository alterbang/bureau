"""Timed administrator access for agents on Windows, confirmed through UAC."""

import json
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

from bureau.core.service_result import localized_message
from bureau.services import root_helper
from bureau.services.root_access import parse_duration


ERROR_CANCELLED = 1223
HELPER_START_TIMEOUT = 30


class ElevationCancelled(Exception):
    """The user closed the UAC prompt."""


def uac_asks_confirmation():
    """Whether elevation needs the user, instead of being granted silently."""
    import winreg

    with winreg.OpenKey(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System",
    ) as key:
        def value(name, default):
            try:
                return winreg.QueryValueEx(key, name)[0]
            except FileNotFoundError:
                return default

        return value("EnableLUA", 1) != 0 and value("ConsentPromptBehaviorAdmin", 5) != 0


def start_elevated(command):
    """Show the UAC prompt and start the command; block until the user answers."""
    import ctypes
    from ctypes import wintypes

    class ExecuteInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG),
            ("hwnd", wintypes.HWND), ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(ExecuteInfo)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    info = ExecuteInfo()
    info.cbSize = ctypes.sizeof(ExecuteInfo)
    info.fMask = 0x100 | 0x400  # SEE_MASK_NOASYNC | SEE_MASK_FLAG_NO_UI
    info.lpVerb = "runas"
    info.lpFile = command[0]
    info.lpParameters = subprocess.list2cmdline(command[1:])
    info.lpDirectory = str(Path(os.environ["SystemRoot"]) / "System32")
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        code = ctypes.get_last_error()
        if code == ERROR_CANCELLED:
            raise ElevationCancelled
        raise ctypes.WinError(code)


class WindowsRootAccessService:
    """Starts and stops the elevated helper that runs commands for agents.

    The helper outlives a Bureau restart and ends when the user signs out.
    A new window always needs a new UAC prompt: the helper cannot be extended.
    """

    def __init__(
        self, *, logger, config_dir, elevate=start_elevated,
        asks_confirmation=uac_asks_confirmation, python=None,
    ):
        self.logger = logger
        self.state_file = Path(config_dir) / root_helper.STATE_NAME
        self.pending_file = self.state_file.with_name("root_helper.pending.json")
        self.elevate = elevate
        self.asks_confirmation = asks_confirmation
        self.python = python or str(Path(sys.executable).with_name("pythonw.exe"))
        self.lock = threading.Lock()

    @staticmethod
    def _error(key, status):
        return {"error": localized_message(key)}, status

    def _write(self, path, data):
        temporary = path.with_suffix(".tmp")
        temporary.unlink(missing_ok=True)
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with open(descriptor, "w", encoding="utf-8") as file:
            json.dump(data, file)
        os.replace(temporary, path)

    def _call(self, request):
        """Return the helper's answer, or None if there is no helper."""
        state = root_helper.load_state(self.state_file)
        if state is None:
            return None
        try:
            return root_helper.call(state, request)
        except (ConnectionRefusedError, root_helper.AuthenticationError):
            # Left by a previous Windows session: the port is closed or reused.
            return None

    def status(self, check_passwordless=False):
        try:
            answer = self._call({"op": "status"})
        except (OSError, EOFError, ValueError):
            self.logger.exception("Unable to read the root access status")
            return self._error("api.rootAccess.helperFailed", 503)
        remaining = answer["remaining"] if answer else 0
        return {
            "available": True, "confirmation": "uac",
            "remaining_seconds": None if remaining is None else round(remaining),
        }, 200

    def open(self, data):
        duration = data.get("duration") if isinstance(data, dict) else None
        seconds = None if duration == "session" else parse_duration(duration)
        if seconds is None and duration != "session":
            return self._error("api.rootAccess.invalidDuration", 400)
        if not self.lock.acquire(blocking=False):
            return self._error("api.rootAccess.confirmationPending", 409)
        try:
            if not self.asks_confirmation():
                return self._error("api.rootAccess.uacDisabled", 409)
            self._start(seconds)
        except ElevationCancelled:
            return self._error("api.rootAccess.uacCancelled", 403)
        except (OSError, EOFError, ValueError):
            self.logger.exception("Unable to enable root access")
            return self._error("api.rootAccess.helperFailed", 503)
        finally:
            self.lock.release()
        self.logger.warning("Root access enabled: %s", duration)
        return self.status()

    def _start(self, seconds):
        key = secrets.token_hex(32)
        with root_helper.listen() as listener:
            try:
                self._write(self.pending_file, {
                    "key": key, "seconds": seconds, "port": listener.getsockname()[1],
                })
                self.elevate([
                    self.python, "-I", str(Path(root_helper.__file__).resolve()),
                    "serve", str(self.pending_file),
                ])
                with self._accept(listener, key) as helper:
                    port = root_helper.receive_message(helper)["port"]
                    self._call({"op": "stop"})
                    self._write(self.state_file, {"key": key, "port": port})
                    root_helper.send_message(helper, {"ready": True})
            finally:
                self.pending_file.unlink(missing_ok=True)

    @staticmethod
    def _accept(listener, key):
        """Wait for the helper, ignoring other local connections."""
        deadline = time.monotonic() + HELPER_START_TIMEOUT
        while (left := deadline - time.monotonic()) > 0:
            listener.settimeout(left)
            connection, _address = listener.accept()
            connection.settimeout(root_helper.AUTH_TIMEOUT)
            try:
                root_helper.authenticate(connection, key, server=True)
                return connection
            except (OSError, EOFError):
                connection.close()
        raise TimeoutError("the elevated helper did not start")

    def close(self):
        with self.lock:
            try:
                self._call({"op": "stop"})
                self.state_file.unlink(missing_ok=True)
            except (OSError, EOFError, ValueError):
                self.logger.exception("Unable to revoke root access")
                return self._error("api.rootAccess.helperStopFailed", 503)
        self.logger.warning("Root access revoked")
        return self.status()

    def shutdown(self):
        """Leave the helper running: access lasts for the Windows session."""
