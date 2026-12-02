"""A fake MPRIS player for testing without touching real Spotify."""

from __future__ import annotations

import asyncio
import contextlib
import logging

from dbus_next import BusType, Variant
from dbus_next.aio import MessageBus
from dbus_next.service import PropertyAccess, ServiceInterface, dbus_property, method

log = logging.getLogger(__name__)

PLAYER_PATH = "/org/mpris/MediaPlayer2"

TRACK_METADATA: dict[str, Variant] = {
    "mpris:trackid": Variant("s", "/com/spotify/track/simulated"),
    "mpris:length": Variant("x", 180_000_000),
    "mpris:artUrl": Variant("s", "https://i.scdn.co/image/simulated"),
    "xesam:album": Variant("s", "Simulated Album"),
    "xesam:albumArtist": Variant("as", ["WarpStream"]),
    "xesam:artist": Variant("as", ["WarpStream"]),
    "xesam:title": Variant("s", "Simulated Song"),
    "xesam:trackNumber": Variant("i", 1),
    "xesam:url": Variant("s", "https://open.spotify.com/track/simulated"),
}

AD_METADATA: dict[str, Variant] = {
    "mpris:trackid": Variant("s", "/com/spotify/ad/simulated"),
    "mpris:length": Variant("x", 30_000_000),
    "xesam:artist": Variant("as", ["Spotify"]),
    "xesam:title": Variant("s", "Advertisement"),
    "xesam:url": Variant("s", "https://open.spotify.com/ad/simulated"),
}


class FakePlayer(ServiceInterface):
    def __init__(self) -> None:
        super().__init__("org.mpris.MediaPlayer2.Player")
        self._metadata = TRACK_METADATA
        self._status = "Playing"
        self._position = 0

    @dbus_property(access=PropertyAccess.READ)
    def PlaybackStatus(self) -> "s":
        return self._status

    @dbus_property(access=PropertyAccess.READ)
    def Metadata(self) -> "a{sv}":
        return self._metadata

    @dbus_property(access=PropertyAccess.READ)
    def Position(self) -> "x":
        return self._position

    @dbus_property(access=PropertyAccess.READ)
    def CanPlay(self) -> "b":
        return True

    @dbus_property(access=PropertyAccess.READ)
    def CanPause(self) -> "b":
        return True

    @dbus_property(access=PropertyAccess.READ)
    def CanGoNext(self) -> "b":
        return True

    @dbus_property(access=PropertyAccess.READ)
    def CanGoPrevious(self) -> "b":
        return True

    @dbus_property(access=PropertyAccess.READ)
    def CanSeek(self) -> "b":
        return False

    @dbus_property(access=PropertyAccess.READ)
    def CanControl(self) -> "b":
        return True

    @method()
    def Play(self):
        self._set_status("Playing")

    @method()
    def Pause(self):
        self._set_status("Paused")

    @method()
    def PlayPause(self):
        self._set_status("Paused" if self._status == "Playing" else "Playing")

    @method()
    def Next(self):
        self.set_metadata(TRACK_METADATA)

    @method()
    def Previous(self):
        self.set_metadata(TRACK_METADATA)

    def _set_status(self, status: str) -> None:
        self._status = status
        self.emit_properties_changed({"PlaybackStatus": status})

    def set_metadata(self, metadata: dict[str, Variant]) -> None:
        self._metadata = metadata
        self.emit_properties_changed({"Metadata": metadata})


class FakeRoot(ServiceInterface):
    def __init__(self, stop: asyncio.Event) -> None:
        super().__init__("org.mpris.MediaPlayer2")
        self._stop = stop

    @dbus_property(access=PropertyAccess.READ)
    def Identity(self) -> "s":
        return "WarpStream Simulator"

    @dbus_property(access=PropertyAccess.READ)
    def CanQuit(self) -> "b":
        return True

    @dbus_property(access=PropertyAccess.READ)
    def CanRaise(self) -> "b":
        return False

    @dbus_property(access=PropertyAccess.READ)
    def HasTrackList(self) -> "b":
        return False

    @dbus_property(access=PropertyAccess.READ)
    def SupportedUriSchemes(self) -> "as":
        return []

    @dbus_property(access=PropertyAccess.READ)
    def SupportedMimeTypes(self) -> "as":
        return []

    @method()
    def Quit(self):
        self._stop.set()

    @method()
    def Raise(self):
        return None


async def _wait_or_stop(stop: asyncio.Event, timeout: float) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), timeout)


async def run_simulator(
    player_name: str = "org.mpris.MediaPlayer2.spotify.test",
    *,
    ad_duration: float = 5.0,
    track_duration: float = 1.5,
    cycles: int = 1,
) -> None:
    bus = await MessageBus(bus_type=BusType.SESSION).connect()
    stop = asyncio.Event()
    player = FakePlayer()
    root = FakeRoot(stop)
    bus.export(PLAYER_PATH, player)
    bus.export(PLAYER_PATH, root)
    await bus.request_name(player_name)
    log.info("Publishing fake MPRIS player as %s", player_name)

    try:
        for _ in range(cycles):
            player.set_metadata(TRACK_METADATA)
            await _wait_or_stop(stop, track_duration)
            if stop.is_set():
                break
            player.set_metadata(AD_METADATA)
            await _wait_or_stop(stop, ad_duration)
            if stop.is_set():
                break
        player.set_metadata(TRACK_METADATA)
        await _wait_or_stop(stop, track_duration)
    finally:
        bus.disconnect()
