"""Small Win32 layer used by the daemon.

The rest of the package talks to these functions so unit tests can replace them with
fakes. Only the calls that need a desktop session live here; process discovery uses
psutil in :mod:`warpstream.spotify`.
"""

from __future__ import annotations

import contextlib
import ctypes
import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass

log = logging.getLogger(__name__)

try:  # pragma: no cover - Windows runtime
    import win32api
    import win32con
    import win32gui
    import win32process
except Exception:  # pragma: no cover - allows import on non-Windows CI
    win32api = None  # type: ignore[assignment]
    win32con = None  # type: ignore[assignment]
    win32gui = None  # type: ignore[assignment]
    win32process = None  # type: ignore[assignment]

VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_MENU = 0x12
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

CLSID_VIRTUAL_DESKTOP_MANAGER = "AA509086-5CA9-4C25-8F95-589D3C07B48A"
IID_IVIRTUAL_DESKTOP_MANAGER = "A5CD92FF-29BE-454C-8D04-D82879FB3F1B"
CLSCTX_ALL = 23
E_ACCESSDENIED = 0x80070005


class Win32Unavailable(RuntimeError):
    """Raised when pywin32 is not installed or unavailable."""


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    pid: int
    title: str
    class_name: str
    rect: tuple[int, int, int, int]
    visible: bool
    minimized: bool
    maximized: bool

    @property
    def area(self) -> int:
        left, top, right, bottom = self.rect
        return max(0, right - left) * max(0, bottom - top)


def _require() -> None:
    if win32gui is None:
        raise Win32Unavailable("pywin32 is missing; install it with `pip install pywin32`")


def _window_info(hwnd: int) -> WindowInfo:
    _require()
    try:
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        # GetWindowPlacement exposes showCmd, which pywin32 does not wrap as IsZoomed.
        _flags, show_cmd, _min_pt, _max_pt, _normal = win32gui.GetWindowPlacement(hwnd)
        return WindowInfo(
            hwnd=hwnd,
            pid=pid,
            title=win32gui.GetWindowText(hwnd) or "",
            class_name=win32gui.GetClassName(hwnd) or "",
            rect=tuple(win32gui.GetWindowRect(hwnd)),
            visible=bool(win32gui.IsWindowVisible(hwnd)),
            minimized=bool(win32gui.IsIconic(hwnd)),
            maximized=show_cmd == win32con.SW_SHOWMAXIMIZED,
        )
    except Exception as exc:  # noqa: BLE001 - windows vanish during enumeration
        log.debug("Could not inspect window %s: %s", hwnd, exc)
        return WindowInfo(hwnd, 0, "", "", (0, 0, 0, 0), False, False, False)


def list_windows() -> list[WindowInfo]:
    _require()
    windows: list[WindowInfo] = []

    def callback(hwnd: int, _extra) -> bool:
        info = _window_info(hwnd)
        if info.pid and (info.title or info.class_name):
            windows.append(info)
        return True

    try:
        win32gui.EnumWindows(callback, None)
    except Exception as exc:  # noqa: BLE001
        log.debug("EnumWindows failed: %s", exc)
    return windows


def find_windows_for_pids(pids: Iterable[int]) -> list[WindowInfo]:
    wanted = set(pids)
    if not wanted:
        return []
    return [window for window in list_windows() if window.pid in wanted]


def choose_main_window(windows: list[WindowInfo]) -> WindowInfo | None:
    if not windows:
        return None

    def rank(window: WindowInfo) -> tuple[int, int, int, int]:
        return (
            int(window.visible),
            int(not window.minimized),
            window.area,
            len(window.title),
        )

    return max(windows, key=rank)


def get_foreground_window() -> WindowInfo | None:
    _require()
    try:
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return None
        return _window_info(hwnd)
    except Exception:  # noqa: BLE001
        return None


def close_window(hwnd: int) -> bool:
    _require()
    try:
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        return True
    except Exception as exc:  # noqa: BLE001
        log.debug("WM_CLOSE failed for hwnd %s: %s", hwnd, exc)
        return False


def _thread_id(hwnd: int) -> int | None:
    if not hwnd:
        return None
    try:
        return win32process.GetWindowThreadProcessId(hwnd)[0]
    except Exception:  # noqa: BLE001 - windows vanish during enumeration
        return None


def _foreground_description() -> str:
    try:
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return "none"
        title = win32gui.GetWindowText(hwnd) or ""
        return f"hwnd {hwnd} ({title!r})"
    except Exception:  # noqa: BLE001
        return "unknown"


def _attach_and_focus(hwnd: int) -> None:
    """Temporarily join the foreground input queue so SetForegroundWindow is allowed."""
    current_thread = win32api.GetCurrentThreadId()
    foreground = win32gui.GetForegroundWindow()
    attached: list[int] = []
    try:
        for thread in {_thread_id(foreground), _thread_id(hwnd)}:
            if thread and thread != current_thread:
                try:
                    win32process.AttachThreadInput(current_thread, thread, True)
                except Exception:  # noqa: BLE001 - try the other thread too
                    continue
                attached.append(thread)
        win32gui.SetForegroundWindow(hwnd)
    finally:
        for thread in attached:
            with contextlib.suppress(Exception):
                win32process.AttachThreadInput(current_thread, thread, False)


def _unlock_foreground() -> None:
    """Simulate an ALT press so Windows releases the foreground lock briefly."""
    win32api.keybd_event(VK_MENU, 0, 0, 0)
    win32api.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)


def focus_window(hwnd: int, attempts: int = 5, delay: float = 0.15) -> bool:
    """Bring ``hwnd`` to the foreground and verify it actually got focus.

    A background process (for example the Task Scheduler service) is normally
    denied by the Windows foreground lock. ``SetForegroundWindow`` fails silently
    in that case, so each attempt verifies the result and escalates through the
    standard workarounds instead of trusting the call.
    """
    _require()
    for attempt in range(max(1, attempts)):
        with contextlib.suppress(Exception):
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.BringWindowToTop(hwnd)
            win32gui.SetForegroundWindow(hwnd)

        if win32gui.GetForegroundWindow() == hwnd:
            log.info("Restored focus to hwnd %s", hwnd)
            return True

        # Join the foreground thread's input queue, then try again.
        with contextlib.suppress(Exception):
            _attach_and_focus(hwnd)
        if win32gui.GetForegroundWindow() == hwnd:
            log.info("Restored focus to hwnd %s after attaching input", hwnd)
            return True

        # A synthetic ALT press makes the next focus change look user-initiated.
        with contextlib.suppress(Exception):
            _unlock_foreground()
            win32gui.SetForegroundWindow(hwnd)
        if win32gui.GetForegroundWindow() == hwnd:
            log.info("Restored focus to hwnd %s after unlocking foreground", hwnd)
            return True

        if attempt + 1 < attempts:
            time.sleep(delay)

    # Last resort. This is undocumented but widely used for focus restoration.
    with contextlib.suppress(Exception):
        ctypes.windll.user32.SwitchToThisWindow(hwnd, True)
    if win32gui.GetForegroundWindow() == hwnd:
        log.info("Restored focus to hwnd %s with SwitchToThisWindow", hwnd)
        return True
    log.warning(
        "Could not restore focus to hwnd %s; foreground is %s",
        hwnd,
        _foreground_description(),
    )
    return False


def apply_window_state(
    window: WindowInfo,
    *,
    rect: tuple[int, int, int, int] | None = None,
    minimized: bool = False,
    maximized: bool = False,
) -> None:
    """Restore Spotify's window geometry without stealing focus."""
    _require()
    try:
        if minimized:
            win32gui.ShowWindow(window.hwnd, win32con.SW_MINIMIZE)
            return
        if maximized:
            win32gui.ShowWindow(window.hwnd, win32con.SW_MAXIMIZE)
            return
        win32gui.ShowWindow(window.hwnd, win32con.SW_SHOWNOACTIVATE)
        if rect:
            left, top, right, bottom = rect
            win32gui.SetWindowPos(
                window.hwnd,
                0,
                left,
                top,
                max(1, right - left),
                max(1, bottom - top),
                win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE,
            )
    except Exception as exc:  # noqa: BLE001
        log.debug("Could not restore Spotify window state: %s", exc)


def send_media_key(vk: int) -> bool:
    _require()
    try:
        win32api.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY, 0)
        win32api.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
        return True
    except Exception as exc:  # noqa: BLE001
        log.debug("Media key 0x%02x failed: %s", vk, exc)
        return False


# ---------------------------------------------------------------------------
# Virtual desktops (best effort; the COM interface is stable but undocumented)
# ---------------------------------------------------------------------------


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid(value: str) -> _GUID:
    parts = value.split("-")
    return _GUID(
        Data1=int(parts[0], 16),
        Data2=int(parts[1], 16),
        Data3=int(parts[2], 16),
        Data4=(ctypes.c_ubyte * 8)(*bytes.fromhex(parts[3] + parts[4])),
    )


class _VirtualDesktopManager:
    def __init__(self) -> None:
        ole32 = ctypes.windll.ole32
        init_hr = ole32.CoInitialize(None)
        self._co_initialized = init_hr in (0, 1)
        self._ptr = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(
            ctypes.byref(_guid(CLSID_VIRTUAL_DESKTOP_MANAGER)),
            None,
            CLSCTX_ALL,
            ctypes.byref(_guid(IID_IVIRTUAL_DESKTOP_MANAGER)),
            ctypes.byref(self._ptr),
        )
        if hr != 0:
            code = hr & 0xFFFFFFFF
            raise OSError(
                f"CoCreateInstance(IVirtualDesktopManager) failed: 0x{code:08x}"
            )
        vtable = ctypes.cast(
            self._ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
        )[0]
        self._vtbl = vtable

    def _fn(self, index: int, *argtypes):
        proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)
        return proto(self._vtbl[index])

    def get_desktop_id(self, hwnd: int) -> bytes | None:
        guid = _GUID()
        fn = self._fn(4, ctypes.c_void_p, ctypes.POINTER(_GUID))
        hr = fn(self._ptr, hwnd, ctypes.byref(guid))
        if hr != 0:
            return None
        return ctypes.string_at(ctypes.byref(guid), ctypes.sizeof(guid))

    def move_window_to_desktop(self, hwnd: int, desktop_id: bytes) -> bool:
        if len(desktop_id) != ctypes.sizeof(_GUID):
            log.warning("Invalid virtual desktop id length: %s", len(desktop_id))
            return False
        guid = _GUID.from_buffer_copy(desktop_id)
        fn = self._fn(5, ctypes.c_void_p, ctypes.POINTER(_GUID))
        hr = fn(self._ptr, hwnd, ctypes.byref(guid))
        code = hr & 0xFFFFFFFF
        if code == E_ACCESSDENIED:
            log.warning(
                "Windows denied moving hwnd %s to its virtual desktop; the public "
                "IVirtualDesktopManager API only moves windows owned by this process",
                hwnd,
            )
            return False
        if code != 0:
            log.warning("MoveWindowToDesktop failed for hwnd %s: 0x%08x", hwnd, code)
            return False
        return True

    def release(self) -> None:
        if self._ptr:
            try:
                release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(self._vtbl[2])
                release(self._ptr)
            except Exception:  # noqa: BLE001
                pass
            self._ptr = ctypes.c_void_p()
        if self._co_initialized:
            with contextlib.suppress(Exception):
                ctypes.windll.ole32.CoUninitialize()
            self._co_initialized = False


def get_window_desktop_id(hwnd: int) -> bytes | None:
    manager = None
    try:
        manager = _VirtualDesktopManager()
        return manager.get_desktop_id(hwnd)
    except Exception as exc:  # noqa: BLE001
        log.debug("Virtual desktop read failed: %s", exc)
        return None
    finally:
        if manager is not None:
            manager.release()


def move_window_to_desktop(hwnd: int, desktop_id: bytes) -> bool:
    manager = None
    try:
        manager = _VirtualDesktopManager()
        return manager.move_window_to_desktop(hwnd, desktop_id)
    except Exception as exc:  # noqa: BLE001
        log.debug("Virtual desktop move failed: %s", exc)
        return False
    finally:
        if manager is not None:
            manager.release()
