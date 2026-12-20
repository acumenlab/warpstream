from __future__ import annotations

from types import SimpleNamespace

from warpstream import windows_api


class FakeWin32Gui:
    def __init__(self, foreground: int = 0) -> None:
        self.foreground = foreground
        self.calls = []

    def IsIconic(self, hwnd: int) -> bool:
        return False

    def ShowWindow(self, hwnd: int, command: int) -> None:
        self.calls.append(("show", hwnd, command))

    def BringWindowToTop(self, hwnd: int) -> None:
        self.calls.append(("top", hwnd))

    def SetForegroundWindow(self, hwnd: int) -> None:
        self.calls.append(("set", hwnd))

    def GetForegroundWindow(self) -> int:
        return self.foreground

    def GetWindowText(self, hwnd: int) -> str:
        return "window"


class FakeWin32Api:
    def __init__(self) -> None:
        self.calls = []

    def GetCurrentThreadId(self) -> int:
        return 1

    def keybd_event(self, vk: int, scan: int, flags: int, extra: int) -> None:
        self.calls.append(("key", vk, flags))


class FakeWin32Process:
    def __init__(self) -> None:
        self.attached = []

    def GetWindowThreadProcessId(self, hwnd: int) -> tuple[int, int]:
        return (hwnd * 10, hwnd * 100)

    def AttachThreadInput(self, attach: int, attach_to: int, flag: bool) -> None:
        self.attached.append((attach, attach_to, flag))


class FakeUser32:
    def __init__(self) -> None:
        self.switched = []

    def SwitchToThisWindow(self, hwnd: int, flag: bool) -> None:
        self.switched.append((hwnd, flag))


def patch_win32(monkeypatch, gui, api=None, process=None) -> None:
    monkeypatch.setattr(windows_api, "win32gui", gui)
    monkeypatch.setattr(windows_api, "win32api", api or FakeWin32Api())
    monkeypatch.setattr(windows_api, "win32process", process or FakeWin32Process())


def test_focus_window_succeeds_on_the_first_try(monkeypatch) -> None:
    gui = FakeWin32Gui(foreground=0)

    def set_foreground(hwnd: int) -> None:
        gui.foreground = hwnd

    gui.SetForegroundWindow = set_foreground
    patch_win32(monkeypatch, gui)

    assert windows_api.focus_window(42, attempts=1)
    assert ("top", 42) in gui.calls


def test_focus_window_attaches_before_setting_foreground(monkeypatch) -> None:
    gui = FakeWin32Gui(foreground=99)
    process = FakeWin32Process()
    original_attach = process.AttachThreadInput
    active: set[int] = set()

    def attach(attach_id: int, attach_to: int, flag: bool) -> None:
        original_attach(attach_id, attach_to, flag)
        if flag:
            active.add(attach_to)
        else:
            active.discard(attach_to)

    process.AttachThreadInput = attach  # type: ignore[method-assign]
    attached_during: list[set[int]] = []

    def set_foreground(hwnd: int) -> None:
        attached_during.append(set(active))
        gui.foreground = hwnd

    gui.SetForegroundWindow = set_foreground
    patch_win32(monkeypatch, gui, process=process)

    assert windows_api.focus_window(42, attempts=1)
    # The very first activation attempt is already attached to both input queues.
    assert attached_during == [{420, 990}]
    assert not active
    assert ("top", 42) in gui.calls


def test_focus_window_uses_alt_unlock_when_attach_is_not_enough(monkeypatch) -> None:
    gui = FakeWin32Gui(foreground=99)
    api = FakeWin32Api()
    unlocked = {"value": False}

    def keybd_event(vk: int, scan: int, flags: int, extra: int) -> None:
        api.calls.append(("key", vk, flags))
        if flags == 0:
            unlocked["value"] = True

    api.keybd_event = keybd_event  # type: ignore[method-assign]

    def set_foreground(hwnd: int) -> None:
        if unlocked["value"]:
            gui.foreground = hwnd

    gui.SetForegroundWindow = set_foreground
    process = FakeWin32Process()
    patch_win32(monkeypatch, gui, api=api, process=process)

    assert windows_api.focus_window(42, attempts=1)
    assert ("key", windows_api.VK_MENU, 0) in api.calls
    assert ("key", windows_api.VK_MENU, windows_api.KEYEVENTF_KEYUP) in api.calls
    # Both activation calls joined the foreground and target input queues.
    assert process.attached.count((1, 990, True)) == 2
    assert process.attached.count((1, 990, False)) == 2


def test_focus_window_unlocks_before_activating_when_attach_fails(monkeypatch) -> None:
    gui = FakeWin32Gui(foreground=99)
    api = FakeWin32Api()
    unlocked = {"value": False}

    def keybd_event(vk: int, scan: int, flags: int, extra: int) -> None:
        api.calls.append(("key", vk, flags))
        if flags == 0:
            unlocked["value"] = True

    api.keybd_event = keybd_event  # type: ignore[method-assign]
    set_calls: list[bool] = []

    def set_foreground(hwnd: int) -> None:
        set_calls.append(unlocked["value"])
        if unlocked["value"]:
            gui.foreground = hwnd

    gui.SetForegroundWindow = set_foreground

    class RejectForegroundAttach(FakeWin32Process):
        def AttachThreadInput(self, attach_id: int, attach_to: int, flag: bool) -> None:
            if attach_to == 990:
                raise OSError("foreground attach denied")
            super().AttachThreadInput(attach_id, attach_to, flag)

    patch_win32(monkeypatch, gui, api=api, process=RejectForegroundAttach())

    assert windows_api.focus_window(42, attempts=1)
    # No activation was attempted before the ALT unlock.
    assert set_calls == [True]
    assert ("key", windows_api.VK_MENU, 0) in api.calls


def test_focus_window_returns_false_when_every_method_fails(monkeypatch) -> None:
    gui = FakeWin32Gui(foreground=99)
    user32 = FakeUser32()
    fake_ctypes = SimpleNamespace(windll=SimpleNamespace(user32=user32))
    patch_win32(monkeypatch, gui)
    monkeypatch.setattr(windows_api, "ctypes", fake_ctypes)

    assert not windows_api.focus_window(42, attempts=1)
    assert user32.switched == [(42, True)]


class FakeDesktopMover:
    def __init__(self, result: bool = True) -> None:
        self.result = result
        self.moved = []
        self.released = False

    def move_window(self, hwnd: int, desktop_id: bytes) -> bool:
        self.moved.append((hwnd, desktop_id))
        return self.result

    def can_move_window(self, hwnd: int) -> bool:
        return self.result

    def release(self) -> None:
        self.released = True


class FakeDesktopManager:
    def __init__(self, result: bool = True) -> None:
        self.result = result
        self.moved = []
        self.released = False

    def move_window_to_desktop(self, hwnd: int, desktop_id: bytes) -> bool:
        self.moved.append((hwnd, desktop_id))
        return self.result

    def release(self) -> None:
        self.released = True


def test_move_window_to_desktop_uses_cross_process_interfaces(monkeypatch) -> None:
    desktop_id = bytes(range(16))
    mover = FakeDesktopMover()
    monkeypatch.setattr(
        windows_api, "_cross_process_desktop_move_available", lambda: True
    )
    monkeypatch.setattr(windows_api, "_ImmersiveDesktopMover", lambda: mover)
    monkeypatch.setattr(
        windows_api, "get_window_desktop_id", lambda hwnd: desktop_id
    )

    assert windows_api.move_window_to_desktop(42, desktop_id)
    assert mover.moved == [(42, desktop_id)]
    assert mover.released


def test_move_window_to_desktop_falls_back_to_public_api(monkeypatch) -> None:
    desktop_id = bytes(range(16))
    mover = FakeDesktopMover(result=False)
    manager = FakeDesktopManager()
    monkeypatch.setattr(
        windows_api, "_cross_process_desktop_move_available", lambda: True
    )
    monkeypatch.setattr(windows_api, "_ImmersiveDesktopMover", lambda: mover)
    monkeypatch.setattr(windows_api, "_VirtualDesktopManager", lambda: manager)

    assert windows_api.move_window_to_desktop(42, desktop_id)
    assert manager.moved == [(42, desktop_id)]
    assert manager.released


def test_move_window_to_desktop_rejects_bad_desktop_id(monkeypatch) -> None:
    mover = FakeDesktopMover()
    monkeypatch.setattr(
        windows_api, "_cross_process_desktop_move_available", lambda: True
    )
    monkeypatch.setattr(windows_api, "_ImmersiveDesktopMover", lambda: mover)

    assert not windows_api.move_window_to_desktop(42, b"short")
    assert mover.moved == []


def test_move_window_to_desktop_rejects_unverified_move(monkeypatch) -> None:
    desktop_id = bytes(range(16))
    mover = FakeDesktopMover()
    manager = FakeDesktopManager()
    monkeypatch.setattr(
        windows_api, "_cross_process_desktop_move_available", lambda: True
    )
    monkeypatch.setattr(windows_api, "_ImmersiveDesktopMover", lambda: mover)
    monkeypatch.setattr(windows_api, "_VirtualDesktopManager", lambda: manager)
    monkeypatch.setattr(
        windows_api, "get_window_desktop_id", lambda hwnd: b"other-desktop!"
    )

    assert not windows_api.move_window_to_desktop(42, desktop_id)
    assert manager.moved == []


def test_can_move_window_to_desktop_uses_the_probe(monkeypatch) -> None:
    mover = FakeDesktopMover(result=True)
    monkeypatch.setattr(
        windows_api, "_cross_process_desktop_move_available", lambda: True
    )
    monkeypatch.setattr(windows_api, "_ImmersiveDesktopMover", lambda: mover)

    assert windows_api.can_move_window_to_desktop(42) is True
    assert mover.released


def test_can_move_window_to_desktop_returns_none_on_older_builds(monkeypatch) -> None:
    monkeypatch.setattr(
        windows_api, "_cross_process_desktop_move_available", lambda: False
    )

    assert windows_api.can_move_window_to_desktop(42) is None
