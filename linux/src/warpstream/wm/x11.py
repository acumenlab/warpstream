"""X11 / XWayland backend built on ``wmctrl`` (and ``xdotool`` when available)."""

from __future__ import annotations

import logging
import shutil
import subprocess

from .base import BackendUnavailable, Window

log = logging.getLogger(__name__)


class X11Backend:
    name = "x11"

    def __init__(self) -> None:
        self._wmctrl = shutil.which("wmctrl")
        self._xdotool = shutil.which("xdotool")
        if not self._wmctrl:
            raise BackendUnavailable("wmctrl is required for the X11 backend")

    @staticmethod
    def _hex(window_id: int) -> str:
        return f"0x{window_id:08x}"

    def _run(self, *args: str) -> str:
        try:
            result = subprocess.run(
                [self._wmctrl, *args],
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.debug("wmctrl %s failed: %s", " ".join(args), exc)
            return ""
        if result.returncode != 0:
            log.debug(
                "wmctrl %s exited %s: %s",
                " ".join(args),
                result.returncode,
                result.stderr.strip(),
            )
        return result.stdout

    def _focused_id(self) -> int:
        if self._xdotool:
            try:
                output = subprocess.check_output(
                    [self._xdotool, "getactivewindow"], text=True, timeout=5
                )
                return int(output.strip())
            except (OSError, subprocess.SubprocessError, ValueError):
                pass
        try:
            output = subprocess.check_output(
                ["xprop", "-root", "_NET_ACTIVE_WINDOW"], text=True, timeout=5
            )
            if "#" in output:
                return int(output.rsplit("#", 1)[1].strip(), 16)
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
        return -1

    async def list_windows(self) -> list[Window]:
        pid_output = self._run("-lp")
        class_output = self._run("-lx")

        classes: dict[int, str] = {}
        for line in class_output.splitlines():
            parts = line.split(None, 4)
            if len(parts) < 5:
                continue
            try:
                window_id = int(parts[0], 16)
            except ValueError:
                continue
            classes[window_id] = parts[2]

        focused = self._focused_id()
        windows: list[Window] = []
        for line in pid_output.splitlines():
            parts = line.split(None, 4)
            if len(parts) < 5:
                continue
            try:
                window_id = int(parts[0], 16)
                desktop = int(parts[1])
                pid = int(parts[2])
            except ValueError:
                continue
            windows.append(
                Window(
                    id=window_id,
                    wm_class=classes.get(window_id, ""),
                    title=parts[4],
                    pid=pid,
                    workspace=desktop,
                    focused=(window_id == focused),
                    sticky=(desktop == -1),
                )
            )
        return windows

    async def details(self, window_id: int) -> Window | None:
        for window in await self.list_windows():
            if window.id == window_id:
                return window
        return None

    async def activate(self, window_id: int) -> None:
        self._run("-i", "-a", self._hex(window_id))

    async def move_to_workspace(self, window_id: int, workspace: int) -> None:
        self._run("-i", "-r", self._hex(window_id), "-t", str(workspace))

    async def set_sticky(self, window_id: int, sticky: bool) -> None:
        flag = "add,sticky" if sticky else "remove,sticky"
        self._run("-i", "-r", self._hex(window_id), "-b", flag)

    async def minimize(self, window_id: int) -> None:
        if self._xdotool:
            try:
                subprocess.run(
                    [self._xdotool, "windowminimize", str(window_id)],
                    check=False,
                    timeout=5,
                )
                return
            except (OSError, subprocess.SubprocessError):
                pass
        self._run("-i", "-r", self._hex(window_id), "-b", "add,hidden")

    async def unminimize(self, window_id: int) -> None:
        self._run("-i", "-a", self._hex(window_id))

    async def maximize(self, window_id: int) -> None:
        self._run(
            "-i",
            "-r",
            self._hex(window_id),
            "-b",
            "add,maximized_vert,maximized_horz",
        )

    async def unmaximize(self, window_id: int) -> None:
        self._run(
            "-i",
            "-r",
            self._hex(window_id),
            "-b",
            "remove,maximized_vert,maximized_horz",
        )

    async def shutdown(self) -> None:
        return None
