"""Windows System Media Transport Controls (SMTC) adapter."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

log = logging.getLogger(__name__)

try:  # pragma: no cover - exercised on Windows with winsdk installed
    from winsdk.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as SessionManager,
    )
except Exception:  # pragma: no cover - tests can inject a fake client
    SessionManager = None  # type: ignore[assignment]


class SmtcUnavailable(RuntimeError):
    """Raised when the WinRT SMTC projection is not available."""


@dataclass(frozen=True)
class SmtcState:
    title: str
    artist: str
    album: str
    playback_status: str
    source_app: str
    can_play: bool = False
    can_pause: bool = False
    can_next: bool = False
    position_s: float = 0.0
    duration_s: float = 0.0

    @property
    def playing(self) -> bool:
        return self.playback_status.upper() in {"PLAYING", "CHANGING"}


class SmtcClient:
    """Read and control the Spotify SMTC session."""

    def __init__(self) -> None:
        self._manager = None
        self._session = None
        self._next_connect = 0.0

    def invalidate(self) -> None:
        """Forget cached WinRT objects, e.g. after Spotify restarts."""
        self._session = None
        self._manager = None

    async def connect(self) -> None:
        if SessionManager is None:
            raise SmtcUnavailable(
                "winsdk is missing; install it with `pip install winsdk`"
            )
        now = time.monotonic()
        if now < self._next_connect:
            raise SmtcUnavailable("SMTC reconnect is throttled")
        self._next_connect = now + 1.0
        self._manager = await SessionManager.request_async()
        self._session = self._find_spotify_session()

    def _find_spotify_session(self):
        if self._manager is None:
            return None
        try:
            sessions = self._manager.get_sessions()
        except Exception as exc:  # noqa: BLE001 - WinRT can transiently fail
            log.debug("SMTC session enumeration failed: %s", exc)
            self.invalidate()
            return None
        for session in sessions or []:
            source = (session.source_app_user_model_id or "").lower()
            if "spotify" in source:
                return session
        current = self._manager.get_current_session()
        if current is not None:
            source = (current.source_app_user_model_id or "").lower()
            if "spotify" in source:
                return current
        return None

    async def _get_session(self):
        if self._manager is None:
            if time.monotonic() < self._next_connect:
                return None
            await self.connect()
        session = self._find_spotify_session()
        if session is not None:
            self._session = session
        return self._session

    async def read(self) -> SmtcState | None:
        try:
            session = await self._get_session()
        except Exception as exc:  # noqa: BLE001 - never kill the watcher
            log.debug("SMTC connect failed: %s", exc)
            return None
        if session is None:
            return None

        try:
            properties = await session.try_get_media_properties_async()
            playback = session.get_playback_info()
            timeline = session.get_timeline_properties()
            controls = getattr(playback, "controls", None)
            status = getattr(playback.playback_status, "name", str(playback.playback_status))
            return SmtcState(
                title=(getattr(properties, "title", "") or "") if properties else "",
                artist=(getattr(properties, "artist", "") or "") if properties else "",
                album=(getattr(properties, "album_title", "") or "") if properties else "",
                playback_status=status,
                source_app=session.source_app_user_model_id or "",
                can_play=bool(getattr(controls, "is_play_enabled", False)),
                can_pause=bool(getattr(controls, "is_pause_enabled", False)),
                can_next=bool(getattr(controls, "is_next_enabled", False)),
                position_s=_seconds(getattr(timeline, "position", None)),
                duration_s=_seconds(getattr(timeline, "end_time", None)),
            )
        except Exception as exc:  # noqa: BLE001 - metadata can change mid-read
            log.debug("SMTC metadata read failed; dropping the stale session: %s", exc)
            self.invalidate()
            return None

    async def play(self) -> bool:
        session = await self._get_session()
        if session is None:
            return False
        try:
            playback = session.get_playback_info()
            if getattr(playback.playback_status, "name", "") == "PLAYING":
                return True
            if hasattr(session, "try_play_async"):
                result = await session.try_play_async()
                if result:
                    return True
            if hasattr(session, "try_toggle_play_pause_async"):
                return bool(await session.try_toggle_play_pause_async())
        except Exception as exc:  # noqa: BLE001
            log.debug("SMTC play failed: %s", exc)
        return False

    async def next(self) -> bool:
        session = await self._get_session()
        if session is None:
            return False
        try:
            return bool(await session.try_skip_next_async())
        except Exception as exc:  # noqa: BLE001
            log.debug("SMTC next failed: %s", exc)
            return False


def _seconds(value) -> float:
    if value is None:
        return 0.0
    if hasattr(value, "total_seconds"):
        return float(value.total_seconds())
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
