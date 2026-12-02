"""Ad detection from Spotify's public MPRIS metadata.

Spotify changes two fields when an advertisement starts:

* ``mpris:trackid`` -> ``/com/spotify/ad/<id>``
* ``xesam:url``     -> ``https://open.spotify.com/ad/<hash>``

Normal tracks use ``/com/spotify/track/<id>`` and
``https://open.spotify.com/track/<id>``. We match either field so detection keeps
working if Spotify changes one of them.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

try:  # pragma: no cover - dbus-next is always installed at runtime
    from dbus_next.signature import Variant
except Exception:  # pragma: no cover
    Variant = None  # type: ignore[assignment]

AD_TRACKID_PREFIXES: tuple[str, ...] = ("/com/spotify/ad",)
AD_URL_MARKERS: tuple[str, ...] = ("/ad/",)

# Deliberately conservative defaults for the optional heuristics.
SPOTIFY_ARTIST_NAMES = {"spotify"}
ADVERTISEMENT_TITLES = {"advertisement", "ad", "advert"}


def unwrap(value: Any) -> Any:
    """Recursively unwrap ``dbus_next.signature.Variant`` objects."""
    if Variant is not None and isinstance(value, Variant):
        return unwrap(value.value)
    if isinstance(value, dict):
        return {unwrap(key): unwrap(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [unwrap(item) for item in value]
    return value


def normalize_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Return plain Python values regardless of whether variants were passed in."""
    return unwrap(dict(metadata or {}))


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    return [str(value)]


def is_ad(
    metadata: dict[str, Any] | None,
    *,
    trackid_prefixes: tuple[str, ...] | list[str] = AD_TRACKID_PREFIXES,
    url_markers: tuple[str, ...] | list[str] = AD_URL_MARKERS,
    heuristics: bool = False,
    min_ad_length_s: float = 5.0,
    max_ad_length_s: float = 120.0,
) -> bool:
    """Return ``True`` when the metadata describes an advertisement."""
    meta = normalize_metadata(metadata)
    trackid = str(meta.get("mpris:trackid") or "")
    url = str(meta.get("xesam:url") or "")

    if any(trackid.startswith(prefix) for prefix in trackid_prefixes):
        return True
    if any(marker in url for marker in url_markers):
        return True

    if not heuristics:
        return False

    artists = {artist.lower() for artist in _as_list(meta.get("xesam:artist"))}
    title = str(meta.get("xesam:title") or "").strip().lower()
    if artists & SPOTIFY_ARTIST_NAMES and title in ADVERTISEMENT_TITLES:
        return True

    length = meta.get("mpris:length")
    if isinstance(length, (int, float)) and not isinstance(length, bool):
        seconds = length / 1_000_000
        if min_ad_length_s <= seconds <= max_ad_length_s and not meta.get("xesam:album"):
            return True

    return False


def ad_identity(metadata: dict[str, Any] | None) -> str:
    """Return a stable identifier for the current ad."""
    meta = normalize_metadata(metadata)
    trackid = str(meta.get("mpris:trackid") or "")
    if trackid:
        return trackid
    url = str(meta.get("xesam:url") or "")
    if url:
        return url
    digest = hashlib.sha1(
        json.dumps(meta, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    return f"ad:{digest}"


@dataclass(frozen=True)
class AdEvent:
    identity: str
    metadata: dict[str, Any]
    detected_at: float


class AdDetector:
    """Debounce raw metadata into one :class:`AdEvent` per ad."""

    def __init__(
        self,
        *,
        debounce_ms: int = 200,
        trackid_prefixes: tuple[str, ...] | list[str] = AD_TRACKID_PREFIXES,
        url_markers: tuple[str, ...] | list[str] = AD_URL_MARKERS,
        heuristics: bool = False,
        min_ad_length_s: float = 5.0,
        max_ad_length_s: float = 120.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.debounce_s = max(0, debounce_ms) / 1000.0
        self.trackid_prefixes = tuple(trackid_prefixes)
        self.url_markers = tuple(url_markers)
        self.heuristics = heuristics
        self.min_ad_length_s = min_ad_length_s
        self.max_ad_length_s = max_ad_length_s
        self._clock = clock
        self._active_identity: str | None = None
        self._last_emit: float | None = None
        self._force_ad = False

    def _matches(self, metadata: dict[str, Any]) -> bool:
        return is_ad(
            metadata,
            trackid_prefixes=self.trackid_prefixes,
            url_markers=self.url_markers,
            heuristics=self.heuristics,
            min_ad_length_s=self.min_ad_length_s,
            max_ad_length_s=self.max_ad_length_s,
        )

    def matches(self, metadata: dict[str, Any] | None) -> bool:
        """Public wrapper so callers use the same patterns as the detector."""
        return self._matches(metadata or {})

    def force_ad_once(self) -> None:
        """Treat the next Playing metadata as an ad, even if it is a normal track.

        This powers ``warpstream test-ad``: it lets the real detection and restart
        path run without waiting for Spotify to insert an advertisement.
        """
        self._force_ad = True

    def feed(self, metadata: dict[str, Any] | None, status: str | None) -> AdEvent | None:
        """Return an event exactly once when a new ad starts playing."""
        if status != "Playing":
            return None
        forced = self._force_ad
        if not forced and not self._matches(metadata or {}):
            self._active_identity = None
            return None

        identity = ad_identity(metadata)
        now = self._clock()
        if identity == self._active_identity:
            return None
        if self._last_emit is not None and now - self._last_emit < self.debounce_s:
            return None

        self._active_identity = identity
        self._last_emit = now
        self._force_ad = False
        return AdEvent(identity=identity, metadata=normalize_metadata(metadata), detected_at=now)

    def reset(self) -> None:
        self._active_identity = None
        self._last_emit = None
        self._force_ad = False
