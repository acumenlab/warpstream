"""Small Win32 layer used by the daemon.

The rest of the package talks to these functions so unit tests can replace them with
fakes. Only the calls that need a desktop session live here; process discovery uses
psutil in :mod:`warpstream.spotify`.
"""

from __future__ import annotations

import contextlib
import ctypes
import logging
import sys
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
CLSID_IMMERSIVE_SHELL = "C2F03A33-21F5-47FA-B4BB-156362A2F239"
IID_ISERVICE_PROVIDER = "6D5140C1-7436-11CE-8034-00AA006009FA"
CLSID_VIRTUAL_DESKTOP_MANAGER_INTERNAL = "C5E0CDCA-7B6E-41B2-9FC4-D93975CC467B"
IID_VIRTUAL_DESKTOP_MANAGER_INTERNAL = "53F5CA0B-158F-4124-900C-057158060B27"
IID_APPLICATION_VIEW_COLLECTION = "1841C6D7-4F9D-42C0-AF41-8747538F10E5"
MIN_CROSS_PROCESS_DESKTOP_BUILD = 26100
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


def _attach_input_queues(hwnd: int) -> tuple[list[int], bool]:
    """Join the foreground and target input queues so activation is allowed.

    Returns the attached thread ids and whether the calling thread is joined to
    the foreground thread, which is what grants permission to change foreground.
    """
    current_thread = win32api.GetCurrentThreadId()
    foreground = win32gui.GetForegroundWindow()
    foreground_thread = _thread_id(foreground)
    foreground_attached = (
        foreground_thread is None or foreground_thread == current_thread
    )
    attached: list[int] = []
    for thread in {foreground_thread, _thread_id(hwnd)}:
        if thread and thread != current_thread:
            try:
                win32process.AttachThreadInput(current_thread, thread, True)
            except Exception:  # noqa: BLE001 - try the other thread too
                continue
            attached.append(thread)
            if thread == foreground_thread:
                foreground_attached = True
    return attached, foreground_attached


def _detach_input_queues(threads: list[int]) -> None:
    current_thread = win32api.GetCurrentThreadId()
    for thread in threads:
        with contextlib.suppress(Exception):
            win32process.AttachThreadInput(current_thread, thread, False)


def _attach_and_focus(hwnd: int, *, unlocked: bool = False) -> bool:
    """Activate ``hwnd`` while joined to the foreground input queue.

    Joining the foreground thread's input queue grants this process permission to
    change the foreground window. Calling ``SetForegroundWindow`` without that
    permission fails and makes Explorer flash the window's taskbar button, so the
    call is only made after attaching (and while still attached).
    """
    attached, foreground_attached = _attach_input_queues(hwnd)
    try:
        if not foreground_attached and not unlocked:
            # Without the foreground input queue the activation would be denied
            # and could flash the taskbar button. Let the caller unlock first.
            return False
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.BringWindowToTop(hwnd)
        win32gui.SetForegroundWindow(hwnd)
        return True
    finally:
        _detach_input_queues(attached)


def _unlock_foreground() -> None:
    """Simulate an ALT press so Windows releases the foreground lock briefly."""
    win32api.keybd_event(VK_MENU, 0, 0, 0)
    win32api.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)


def focus_window(hwnd: int, attempts: int = 5, delay: float = 0.15) -> bool:
    """Bring ``hwnd`` to the foreground and verify it actually got focus.

    A background process (for example the Task Scheduler service) is normally
    denied by the Windows foreground lock. When Windows denies an activation it
    flashes the target's taskbar button, which is the visible glitch we want to
    avoid. Always attach to the foreground input queue before making an activation
    request instead of issuing a bare ``SetForegroundWindow`` call first.
    """
    _require()
    for attempt in range(max(1, attempts)):
        if win32gui.GetForegroundWindow() == hwnd:
            return True

        with contextlib.suppress(Exception):
            _attach_and_focus(hwnd)
        if win32gui.GetForegroundWindow() == hwnd:
            log.info("Restored focus to hwnd %s", hwnd)
            return True

        # If attaching was not enough (for example when the foreground window is
        # elevated), a synthetic ALT press releases the foreground lock so the
        # next activation is accepted instead of flashing the taskbar.
        with contextlib.suppress(Exception):
            _unlock_foreground()
            _attach_and_focus(hwnd, unlocked=True)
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


def _com_vtable(ptr) -> ctypes.Array:
    return ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]


def _com_call(ptr, index: int, *argtypes):
    proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)
    return proto(_com_vtable(ptr)[index])


def _com_release(ptr) -> None:
    if not ptr or not ptr.value:
        return
    try:
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(
            _com_vtable(ptr)[2]
        )
        release(ptr)
    except Exception:  # noqa: BLE001 - releasing a broken COM pointer must not raise
        pass


def _cross_process_desktop_move_available() -> bool:
    """Return whether this Windows build exposes the shell interfaces we need.

    The interface layout is build-specific. Windows 11 24H2 (build 26100) and
    newer use the layout below, including 25H2/26H2. Older builds are skipped
    rather than calling an interface whose vtable may not match.
    """
    try:
        return sys.getwindowsversion().build >= MIN_CROSS_PROCESS_DESKTOP_BUILD
    except Exception:  # noqa: BLE001 - non-Windows test environments
        return False


def _desktop_matches(hwnd: int, desktop_id: bytes) -> bool | None:
    """Read back the desktop ID, retrying briefly after a move."""
    for attempt in range(3):
        current = get_window_desktop_id(hwnd)
        if current == desktop_id:
            return True
        if current is None:
            return None
        if attempt < 2:
            time.sleep(0.1)
    return False


class _ImmersiveDesktopMover:
    """Move another process's window between virtual desktops.

    The documented ``IVirtualDesktopManager`` API only moves windows owned by
    the caller, which is why Spotify's window returns ``E_ACCESSDENIED``. The
    shell exposes ``IVirtualDesktopManagerInternal`` and
    ``IApplicationViewCollection`` through ``ImmersiveShell``; those can move
    any top-level view. The interfaces are undocumented, so every step is
    checked and the caller falls back safely when they are unavailable.
    """

    def __init__(self) -> None:
        self._co_initialized = False
        self._shell = ctypes.c_void_p()
        self._manager = ctypes.c_void_p()
        self._views = ctypes.c_void_p()

        ole32 = ctypes.windll.ole32
        init_hr = ole32.CoInitialize(None)
        self._co_initialized = init_hr in (0, 1)
        try:
            hr = ole32.CoCreateInstance(
                ctypes.byref(_guid(CLSID_IMMERSIVE_SHELL)),
                None,
                CLSCTX_ALL,
                ctypes.byref(_guid(IID_ISERVICE_PROVIDER)),
                ctypes.byref(self._shell),
            )
            if hr != 0:
                raise OSError(
                    "CoCreateInstance(ImmersiveShell) failed: "
                    f"0x{hr & 0xFFFFFFFF:08x}"
                )

            query_service = _com_call(
                self._shell,
                3,
                ctypes.POINTER(_GUID),
                ctypes.POINTER(_GUID),
                ctypes.POINTER(ctypes.c_void_p),
            )
            hr = query_service(
                self._shell,
                ctypes.byref(_guid(CLSID_VIRTUAL_DESKTOP_MANAGER_INTERNAL)),
                ctypes.byref(_guid(IID_VIRTUAL_DESKTOP_MANAGER_INTERNAL)),
                ctypes.byref(self._manager),
            )
            if hr != 0:
                raise OSError(
                    "QueryService(IVirtualDesktopManagerInternal) failed: "
                    f"0x{hr & 0xFFFFFFFF:08x}"
                )

            # IApplicationViewCollection is registered under its own IID.
            hr = query_service(
                self._shell,
                ctypes.byref(_guid(IID_APPLICATION_VIEW_COLLECTION)),
                ctypes.byref(_guid(IID_APPLICATION_VIEW_COLLECTION)),
                ctypes.byref(self._views),
            )
            if hr != 0:
                raise OSError(
                    "QueryService(IApplicationViewCollection) failed: "
                    f"0x{hr & 0xFFFFFFFF:08x}"
                )
        except Exception:
            self.release()
            raise

    def _view_for_hwnd(self, hwnd: int):
        view = ctypes.c_void_p()
        get_view = _com_call(
            self._views,
            6,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        )
        hr = get_view(self._views, hwnd, ctypes.byref(view))
        if hr != 0:
            log.debug(
                "GetViewForHwnd failed for hwnd %s: 0x%08x",
                hwnd,
                hr & 0xFFFFFFFF,
            )
            return None
        return view

    def can_move_window(self, hwnd: int) -> bool | None:
        view = self._view_for_hwnd(hwnd)
        if view is None:
            return None
        try:
            can_move = _com_call(
                self._manager,
                5,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_int),
            )
            result = ctypes.c_int()
            hr = can_move(self._manager, view, ctypes.byref(result))
            if hr != 0:
                return None
            return bool(result.value)
        finally:
            _com_release(view)

    def _find_desktop(self, desktop_id: bytes):
        if len(desktop_id) != ctypes.sizeof(_GUID):
            return None
        guid = _GUID.from_buffer_copy(desktop_id)
        desktop = ctypes.c_void_p()
        find_desktop = _com_call(
            self._manager,
            14,
            ctypes.POINTER(_GUID),
            ctypes.POINTER(ctypes.c_void_p),
        )
        hr = find_desktop(self._manager, ctypes.byref(guid), ctypes.byref(desktop))
        if hr != 0:
            log.debug("FindDesktop failed: 0x%08x", hr & 0xFFFFFFFF)
            return None
        return desktop

    def move_window(self, hwnd: int, desktop_id: bytes) -> bool:
        view = self._view_for_hwnd(hwnd)
        if view is None:
            return False
        desktop = None
        try:
            desktop = self._find_desktop(desktop_id)
            if desktop is None:
                return False
            move_view = _com_call(
                self._manager,
                4,
                ctypes.c_void_p,
                ctypes.c_void_p,
            )
            hr = move_view(self._manager, view, desktop)
            if hr != 0:
                log.debug(
                    "MoveViewToDesktop failed for hwnd %s: 0x%08x",
                    hwnd,
                    hr & 0xFFFFFFFF,
                )
                return False
            return True
        finally:
            if desktop is not None:
                _com_release(desktop)
            _com_release(view)

    def release(self) -> None:
        for name in ("_views", "_manager", "_shell"):
            ptr = getattr(self, name)
            _com_release(ptr)
            setattr(self, name, ctypes.c_void_p())
        if self._co_initialized:
            with contextlib.suppress(Exception):
                ctypes.windll.ole32.CoUninitialize()
            self._co_initialized = False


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


def can_move_window_to_desktop(hwnd: int) -> bool | None:
    """Probe whether the shell can move ``hwnd`` between virtual desktops.

    Returns ``None`` when the probe itself is unavailable on this Windows build.
    This is read-only and does not move the window.
    """
    if not _cross_process_desktop_move_available():
        return None
    mover = None
    try:
        mover = _ImmersiveDesktopMover()
        return mover.can_move_window(hwnd)
    except Exception as exc:  # noqa: BLE001
        log.debug("Virtual desktop move probe failed: %s", exc)
        return None
    finally:
        if mover is not None:
            mover.release()


def move_window_to_desktop(hwnd: int, desktop_id: bytes) -> bool:
    if len(desktop_id) != ctypes.sizeof(_GUID):
        log.warning("Invalid virtual desktop id length: %s", len(desktop_id))
        return False

    if _cross_process_desktop_move_available():
        mover = None
        try:
            mover = _ImmersiveDesktopMover()
            if mover.move_window(hwnd, desktop_id):
                matches = _desktop_matches(hwnd, desktop_id)
                if matches is False:
                    log.warning(
                        "Windows reported a desktop move for hwnd %s, but the "
                        "window is still on another desktop",
                        hwnd,
                    )
                    return False
                if matches is None:
                    log.debug(
                        "Moved hwnd %s but could not verify its virtual desktop",
                        hwnd,
                    )
                else:
                    log.info(
                        "Moved hwnd %s to its original virtual desktop", hwnd
                    )
                return True
            log.debug("Cross-process virtual desktop move failed for hwnd %s", hwnd)
        except Exception as exc:  # noqa: BLE001 - fall through to the public API
            log.debug("Cross-process virtual desktop move unavailable: %s", exc)
        finally:
            if mover is not None:
                mover.release()

    # Fallback for windows owned by this process, and for older Windows builds.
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
