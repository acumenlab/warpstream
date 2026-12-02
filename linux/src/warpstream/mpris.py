"""MPRIS watcher for the Spotify desktop client."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Callable
from typing import Any

from dbus_next import BusType
from dbus_next.aio import MessageBus

from .detect import normalize_metadata

log = logging.getLogger(__name__)

PLAYER_PATH = "/org/mpris/MediaPlayer2"
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
ROOT_IFACE = "org.mpris.MediaPlayer2"
DBUS_NAME = "org.freedesktop.DBus"
DBUS_PATH = "/org/freedesktop/DBus"

MetadataCallback = Callable[[dict[str, Any], str], None]


class MprisWatcher:
    """Attach to Spotify's MPRIS interface and emit metadata changes.

    The watcher is deliberately resilient: Spotify may not be running when the daemon
    starts, and it disappears and reappears on every ad restart.
    """

    def __init__(
        self,
        player_name: str = "org.mpris.MediaPlayer2.spotify",
        *,
        poll_interval_s: float = 1.0,
        bus: MessageBus | None = None,
    ) -> None:
        self.player_name = player_name
        self.poll_interval_s = poll_interval_s
        self._bus = bus
        self._owns_bus = bus is None
        self._iface = None
        self._root = None
        self._props = None
        self._callbacks: list[MetadataCallback] = []
        self._last_key: str | None = None
        self._poll_task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self._attached = asyncio.Event()
        self.play_count = 0

    def on_event(self, callback: MetadataCallback) -> None:
        self._callbacks.append(callback)

    @property
    def attached(self) -> bool:
        return self._iface is not None

    @property
    def bus(self) -> MessageBus | None:
        return self._bus

    async def connect(self) -> None:
        """Connect the session bus without attaching to the player yet."""
        if self._bus is None:
            self._bus = await MessageBus(bus_type=BusType.SESSION).connect()

    async def start(self) -> None:
        await self.connect()

        introspection = await self._bus.introspect(DBUS_NAME, DBUS_PATH)
        dbus_obj = self._bus.get_proxy_object(DBUS_NAME, DBUS_PATH, introspection)
        dbus_iface = dbus_obj.get_interface(DBUS_NAME)
        dbus_iface.on_name_owner_changed(self._on_name_owner_changed)

        await self._try_attach()
        self._poll_task = asyncio.create_task(self._poll_loop(), name="warpstream-mpris-poll")

    async def stop(self) -> None:
        if self._poll_task is not None:
            self._poll_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._poll_task
            self._poll_task = None
        self._iface = None
        self._root = None
        self._props = None
        self._attached.clear()
        if self._owns_bus and self._bus is not None:
            self._bus.disconnect()
            self._bus = None

    async def _try_attach(self) -> bool:
        async with self._lock:
            if self._iface is not None:
                return True
            if self._bus is None:
                return False
            try:
                introspection = await self._bus.introspect(self.player_name, PLAYER_PATH)
            except Exception as exc:  # noqa: BLE001 - service may simply be absent
                log.debug("MPRIS player %s is not available yet: %s", self.player_name, exc)
                return False

            obj = self._bus.get_proxy_object(self.player_name, PLAYER_PATH, introspection)
            try:
                iface = obj.get_interface(PLAYER_IFACE)
                root = obj.get_interface(ROOT_IFACE)
                props = obj.get_interface("org.freedesktop.DBus.Properties")
            except Exception as exc:  # noqa: BLE001
                log.debug("MPRIS interface missing on %s: %s", self.player_name, exc)
                return False

            props.on_properties_changed(self._on_properties_changed)
            self._iface = iface
            self._root = root
            self._props = props
            self._attached.set()
            log.info("Attached to %s", self.player_name)
            await self._refresh(force=True)
            return True

    def _detach(self, reason: str) -> None:
        if self._iface is not None:
            log.info("Detached from %s (%s)", self.player_name, reason)
        self._iface = None
        self._root = None
        self._props = None
        self._last_key = None
        self._attached.clear()

    def _on_name_owner_changed(self, name: str, old_owner: str, new_owner: str) -> None:
        if name != self.player_name:
            return
        if new_owner:
            self._detach("name owner changed")
            asyncio.create_task(self._try_attach())
        else:
            self._detach("name owner disappeared")

    def force_detach(self, reason: str = "forced") -> None:
        """Drop the current proxy so the next attach targets a new process."""
        self._detach(reason)

    def _on_properties_changed(
        self,
        interface_name: str,
        changed_properties: dict[str, Any],
        invalidated_properties: list[str],
    ) -> None:
        if interface_name != PLAYER_IFACE:
            return
        asyncio.create_task(self._refresh())

    async def _refresh(self, *, force: bool = False) -> None:
        if self._iface is None:
            return
        try:
            metadata = normalize_metadata(await self._iface.get_metadata())
            status = await self._iface.get_playback_status()
        except Exception as exc:  # noqa: BLE001 - service can vanish mid-call
            log.debug("MPRIS refresh failed: %s", exc)
            self._detach("refresh failed")
            return

        key = json.dumps([metadata, status], sort_keys=True, default=str)
        if not force and key == self._last_key:
            return
        self._last_key = key

        for callback in list(self._callbacks):
            try:
                callback(metadata, status)
            except Exception:  # noqa: BLE001 - one bad callback must not kill the watcher
                log.exception("MPRIS callback failed")

    async def _poll_loop(self) -> None:
        while True:
            await asyncio.sleep(self.poll_interval_s)
            if self._iface is None:
                await self._try_attach()
            else:
                await self._refresh()

    async def wait_until_attached(self, timeout: float) -> bool:
        try:
            await asyncio.wait_for(self._attached.wait(), timeout)
            return True
        except TimeoutError:
            return False

    async def wait_until_detached(self, timeout: float) -> bool:
        deadline = asyncio.get_running_loop().time() + timeout
        while self._iface is not None:
            if asyncio.get_running_loop().time() >= deadline:
                return False
            await asyncio.sleep(0.05)
        return True

    async def get_state(self) -> tuple[dict[str, Any] | None, str | None]:
        if self._iface is None:
            return None, None
        try:
            metadata = normalize_metadata(await self._iface.get_metadata())
            status = await self._iface.get_playback_status()
            return metadata, status
        except Exception:  # noqa: BLE001
            return None, None

    async def play(self) -> bool:
        if self._iface is None:
            return False
        try:
            await self._iface.call_play()
            self.play_count += 1
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("MPRIS Play failed: %s", exc)
            return False

    async def next_track(self) -> bool:
        if self._iface is None:
            return False
        try:
            await self._iface.call_next()
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("MPRIS Next failed: %s", exc)
            return False

    async def quit(self) -> bool:
        if self._root is None:
            return False
        try:
            await self._root.call_quit()
            return True
        except Exception as exc:  # noqa: BLE001 - Quit is optional in MPRIS
            log.debug("MPRIS Quit failed: %s", exc)
            return False
