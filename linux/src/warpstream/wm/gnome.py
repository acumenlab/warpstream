"""GNOME Wayland backend using the Window Calls extension.

The extension exports ``org.gnome.Shell.Extensions.Windows`` on gnome-shell's unique
D-Bus name. It is the only practical way for a normal user process to list, focus, and
move native Wayland windows without a custom shell extension.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess

from dbus_next import BusType, Message
from dbus_next.aio import MessageBus

from .base import BackendUnavailable, Window

log = logging.getLogger(__name__)

SHELL_NAME = "org.gnome.Shell"
WINDOWS_PATH = "/org/gnome/Shell/Extensions/Windows"
WINDOWS_IFACE = "org.gnome.Shell.Extensions.Windows"


class GnomeBackend:
    name = "gnome"

    def __init__(self, bus: MessageBus | None = None) -> None:
        self._bus = bus
        self._owns_bus = bus is None
        self._iface = None
        self._wmctrl = shutil.which("wmctrl")

    async def connect(self) -> None:
        if self._bus is None:
            self._bus = await MessageBus(bus_type=BusType.SESSION).connect()

        try:
            reply = await self._bus.call(
                Message(
                    destination="org.freedesktop.DBus",
                    path="/org/freedesktop/DBus",
                    interface="org.freedesktop.DBus",
                    member="GetNameOwner",
                    signature="s",
                    body=[SHELL_NAME],
                )
            )
        except Exception as exc:  # noqa: BLE001
            raise BackendUnavailable(f"Could not find {SHELL_NAME}: {exc}") from exc

        if not reply.body:
            raise BackendUnavailable(f"{SHELL_NAME} is not running")
        shell_name = reply.body[0]

        try:
            introspection = await self._bus.introspect(shell_name, WINDOWS_PATH)
        except Exception as exc:  # noqa: BLE001
            raise BackendUnavailable(
                "The Window Calls extension is not available. Install and enable "
                "window-calls@domandoman.xyz to restore focus on Wayland."
            ) from exc

        obj = self._bus.get_proxy_object(shell_name, WINDOWS_PATH, introspection)
        try:
            self._iface = obj.get_interface(WINDOWS_IFACE)
        except Exception as exc:  # noqa: BLE001
            raise BackendUnavailable("Window Calls D-Bus interface is missing") from exc

    async def list_windows(self) -> list[Window]:
        if self._iface is None:
            raise BackendUnavailable("GNOME backend is not connected")
        try:
            raw = await self._iface.call_list()
        except Exception as exc:  # noqa: BLE001 - the extension may have reloaded
            raise BackendUnavailable(
                "Window Calls List failed; the extension may have been reloaded"
            ) from exc
        data = json.loads(raw)
        sticky_pids = self._sticky_pids()

        windows: list[Window] = []
        for item in data:
            pid = int(item.get("pid") or 0)
            windows.append(
                Window(
                    id=int(item.get("id") or 0),
                    wm_class=str(item.get("wm_class") or ""),
                    title=str(item.get("title") or ""),
                    pid=pid,
                    workspace=int(item.get("workspace", -1)),
                    focused=bool(item.get("focus")),
                    sticky=sticky_pids.get(pid, False),
                )
            )
        return windows

    def _sticky_pids(self) -> dict[int, bool]:
        if not self._wmctrl:
            return {}
        try:
            output = subprocess.check_output(
                [self._wmctrl, "-lp"], text=True, timeout=5
            )
        except (OSError, subprocess.SubprocessError):
            return {}
        sticky: dict[int, bool] = {}
        for line in output.splitlines():
            parts = line.split(None, 4)
            if len(parts) < 3:
                continue
            try:
                desktop = int(parts[1])
                pid = int(parts[2])
            except ValueError:
                continue
            if desktop == -1:
                sticky[pid] = True
        return sticky

    async def details(self, window_id: int) -> Window | None:
        windows = await self.list_windows()
        target = next((window for window in windows if window.id == window_id), None)
        if target is None:
            return None
        try:
            raw = await self._iface.call_details(window_id)
            data = json.loads(raw)
        except Exception:  # noqa: BLE001 - Details is best-effort
            return target
        return Window(
            id=target.id,
            wm_class=target.wm_class,
            title=target.title,
            pid=target.pid,
            workspace=target.workspace,
            focused=target.focused,
            minimized=bool(data.get("minimized")),
            maximized=bool(
                data.get("maximized")
                or data.get("maximized_horizontally")
                or data.get("maximized_vertically")
            ),
            sticky=target.sticky,
        )

    async def activate(self, window_id: int) -> None:
        await self._iface.call_activate(window_id)

    async def move_to_workspace(self, window_id: int, workspace: int) -> None:
        await self._iface.call_move_to_workspace(window_id, workspace)

    async def set_sticky(self, window_id: int, sticky: bool) -> None:
        if not self._wmctrl:
            log.debug("wmctrl is not available; cannot change sticky state")
            return
        windows = await self.list_windows()
        target = next((window for window in windows if window.id == window_id), None)
        if target is None:
            return
        x11_id = self._x11_id_for_pid(target.pid)
        if x11_id is None:
            log.debug("Could not map pid %s to an X11 window", target.pid)
            return
        flag = "add,sticky" if sticky else "remove,sticky"
        subprocess.run(
            [self._wmctrl, "-i", "-r", x11_id, "-b", flag],
            check=False,
            timeout=5,
        )

    def _x11_id_for_pid(self, pid: int) -> str | None:
        if not self._wmctrl:
            return None
        try:
            output = subprocess.check_output(
                [self._wmctrl, "-lp"], text=True, timeout=5
            )
        except (OSError, subprocess.SubprocessError):
            return None
        for line in output.splitlines():
            parts = line.split(None, 4)
            if len(parts) < 3:
                continue
            try:
                if int(parts[2]) == pid:
                    return parts[0]
            except ValueError:
                continue
        return None

    async def minimize(self, window_id: int) -> None:
        await self._iface.call_minimize(window_id)

    async def unminimize(self, window_id: int) -> None:
        await self._iface.call_unminimize(window_id)

    async def maximize(self, window_id: int) -> None:
        await self._iface.call_maximize(window_id)

    async def unmaximize(self, window_id: int) -> None:
        await self._iface.call_unmaximize(window_id)

    async def shutdown(self) -> None:
        if self._owns_bus and self._bus is not None:
            self._bus.disconnect()
            self._bus = None
