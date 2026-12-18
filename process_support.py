"""Primitive su processi e lock, portabili fra Linux e Windows.

Modulo foglia: non importa `app.py`, non legge costanti di configurazione e non
dipende dal livello web. Vedere la struttura dei moduli in docs/ARCHITECTURE.md.
"""

import os
import sys

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


def lock_exclusive_nonblocking(handle):
    """Acquisisce un lock esclusivo non bloccante, rilasciato alla chiusura del file."""
    if sys.platform == "win32":
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise BlockingIOError(*exc.args) from exc
    else:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def process_exists(pid):
    """Indica se un processo è attivo, senza inviargli segnali.

    Su Windows os.kill(pid, 0) termina il processo invece di verificarlo.
    """
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED: esiste ma è protetto
        try:
            exit_code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return True
            return exit_code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True
