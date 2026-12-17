"""Single-instance guard for the background clipboard monitor."""
import ctypes
import os

_ERROR_ALREADY_EXISTS = 183
APP_MUTEX_NAME = "Local\\Lumina-ClipboardMonitor"


class SingleInstance:
    """Windows named-mutex lock; a second live monitor exits before starting."""

    def __init__(self, name):
        self.name = name
        self._handle = None

    def acquire(self):
        if self._handle is not None:
            return True
        if os.name != "nt":
            self._handle = True
            return True
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel32.CreateMutexW(None, False, self.name)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle(handle)
            return False
        self._handle = handle
        return True

    def close(self):
        handle = self._handle
        self._handle = None
        if handle is None or os.name != "nt":
            return
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle(handle)

    def __enter__(self):
        if not self.acquire():
            raise RuntimeError("Lumina is already running for this configuration")
        return self

    def __exit__(self, *exc_info):
        self.close()
