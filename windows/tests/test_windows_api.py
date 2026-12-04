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


def test_focus_window_attaches_to_the_foreground_thread_when_denied(monkeypatch) -> None:
    gui = FakeWin32Gui(foreground=99)
    set_calls = {"count": 0}

    def set_foreground(hwnd: int) -> None:
        set_calls["count"] += 1
        if set_calls["count"] > 1:
            gui.foreground = hwnd

    gui.SetForegroundWindow = set_foreground
    process = FakeWin32Process()
    patch_win32(monkeypatch, gui, process=process)

    assert windows_api.focus_window(42, attempts=1)
    # The current thread joins both the foreground and target input queues.
    assert (1, 990, True) in process.attached
    assert (1, 990, False) in process.attached
    assert (1, 420, True) in process.attached


def test_focus_window_returns_false_when_every_method_fails(monkeypatch) -> None:
    gui = FakeWin32Gui(foreground=99)
    user32 = FakeUser32()
    fake_ctypes = SimpleNamespace(windll=SimpleNamespace(user32=user32))
    patch_win32(monkeypatch, gui)
    monkeypatch.setattr(windows_api, "ctypes", fake_ctypes)

    assert not windows_api.focus_window(42, attempts=1)
    assert user32.switched == [(42, True)]
