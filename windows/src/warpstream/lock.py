"""A single-instance mutex for the Windows daemon.

A named Windows mutex is released by the OS when the process exits, so a crashed daemon
never leaves a stale lock behind.
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

from .config import DEFAULT_STATE_DIR

ERROR_ALREADY_EXISTS = 183


class AlreadyRunning(RuntimeError):
    """Raised when another WarpStream daemon already holds the mutex."""


class InstanceLock:
    def __init__(self, name: str = r"Local\WarpStreamDaemon") -> None:
        self.name = name
        self.path = DEFAULT_STATE_DIR / "warpstream.lock"
        self._handle = None

    def acquire(self) -> None:
        if os.name != "nt":  # pragma: no cover - non-Windows development
            return

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CreateMutexW.argtypes = [
            wintypes.LPVOID,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        ]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        ctypes.set_last_error(0)
        handle = kernel32.CreateMutexW(None, False, self.name)
        if not handle:
            raise OSError(ctypes.get_last_error(), "CreateMutexW failed")
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            raise AlreadyRunning("another WarpStream daemon is already running")

        self._handle = handle
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(str(os.getpid()), encoding="utf-8")
        except OSError:
            pass

    def release(self) -> None:
        if self._handle is None or os.name != "nt":
            return
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle(self._handle)
        self._handle = None
