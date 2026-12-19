"""Ad detection from Spotify's Windows window title and SMTC metadata.

Spotify's desktop window title is the strongest local signal: during an ad it usually
becomes ``Advertisement`` (or a localized equivalent), while SMTC may still expose the
previous track for a moment. SMTC is therefore used as a playback gate and context source,
not as the sole ad detector.
"""

from __future__ import annotations

import hashlib
import json
import time
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

DEFAULT_AD_TITLES: tuple[str, ...] = ("Advertisement", "Ad", "Advert")
DEFAULT_AD_ARTISTS: tuple[str, ...] = ("Spotify",)
APP_TITLES = {
    "spotify",
    "spotify free",
    "spotify premium",
    "spotify open",
    "spotify - web player",
}
PAUSED_STATES = {"PAUSED", "STOPPED", "CLOSED"}


@dataclass(frozen=True)
class MediaState:
    """A normalized snapshot of Spotify's title/SMTC state."""

    title: str = ""
    artist: str = ""
    album: str = ""
    playback_status: str = "UNKNOWN"
    source_app: str = ""
    window_title: str = ""
    window_pid: int | None = None

    @property
    def effective_title(self) -> str:
        return self.window_title or self.title

    @property
    def titles(self) -> tuple[str, ...]:
        """Every title worth matching, most specific first.

        Spotify builds disagree about this: some put ``Artist - Track`` in the window
        title, others leave a static app name there and only SMTC carries the track. An
        ad is reported if *either* source shows an ad title.
        """
        candidates: list[str] = []
        for value in (self.window_title, self.title):
            if value and value not in candidates:
                candidates.append(value)
        return tuple(candidates)


@dataclass(frozen=True)
class AdEvent:
    identity: str
    state: MediaState
    detected_at: float


def _fold(value: str) -> str:
    return (
        unicodedata.normalize("NFKD", value)
        .encode("ascii", "ignore")
        .decode("ascii")
        .strip()
        .casefold()
    )


def is_ad_title(
    title: str,
    patterns: Iterable[str] = DEFAULT_AD_TITLES,
) -> bool:
    """Return ``True`` when ``title`` matches a configured ad-title pattern."""
    folded = _fold(title)
    if not folded:
        return False

    for pattern in patterns:
        candidate = _fold(pattern)
        if not candidate:
            continue
        if folded == candidate:
            return True
        # Spotify appends counts/labels with separators, e.g. "Advertisement • 1 of 3".
        if folded.startswith(candidate) and len(folded) > len(candidate):
            remainder = folded[len(candidate) :]
            if remainder[0] in " •|:·-(\t":
                return True
    return False


def _creative_window_key(state: MediaState) -> str | None:
    """Return the folded title when the Spotify window looks like ad copy.

    Normal playback titles are ``Artist - Track`` or a static app title. Ad UI replaces
    the whole title with copy that has neither, e.g. ``Listen to music, ad-free.``.
    """
    window_title = state.window_title.strip()
    if not window_title or " - " in window_title:
        return None
    folded = _fold(window_title)
    if not folded or folded in APP_TITLES:
        return None
    return folded


def _smtc_key(state: MediaState) -> tuple[str, str]:
    return (_fold(state.title), _fold(state.artist))


def _reports_ad_artist(state: MediaState, ad_artists: Iterable[str]) -> bool:
    folded_artist = _fold(state.artist)
    return bool(folded_artist) and folded_artist in {
        _fold(value) for value in ad_artists if _fold(value)
    }


def _looks_like_ad_pattern(
    state: MediaState, ad_artists: Iterable[str] = DEFAULT_AD_ARTISTS
) -> bool:
    """Detect ad creatives that do not use the literal word "Advertisement".

    Spotify's ad UI replaces the whole ``Artist - Track`` window title with marketing copy,
    e.g. ``Listen to music, ad-free.``. While that happens SMTC can keep the previous
    track for a few seconds, so the shape mismatch is the fastest reliable signal.

    Guardrails: only while a window title exists, it is not a known app title, it has no
    ``Artist - Track`` separator, and either SMTC reports Spotify as the artist or the
    window title disagrees with SMTC's track title.
    """
    window_title = state.window_title.strip()
    folded_window = _creative_window_key(state)
    if not window_title or folded_window is None:
        return False

    if _reports_ad_artist(state, ad_artists):
        return True

    folded_artist = _fold(state.artist)
    folded_title = _fold(state.title)
    if not (folded_artist and folded_title):
        return False
    # Ignore differences like "Song (Remastered)" vs "Song"; that is not an ad.
    return not (folded_title in folded_window or folded_window in folded_title)


def is_ad(
    state: MediaState,
    *,
    ad_titles: Iterable[str] = DEFAULT_AD_TITLES,
    ad_artists: Iterable[str] = DEFAULT_AD_ARTISTS,
    title_pattern_heuristic: bool = True,
) -> bool:
    if any(is_ad_title(title, ad_titles) for title in state.titles):
        return True
    return title_pattern_heuristic and _looks_like_ad_pattern(state, ad_artists)


def ad_identity(state: MediaState) -> str:
    """Return a stable identifier for the current ad/track."""
    payload = {
        "title": state.effective_title,
        "artist": state.artist,
        "album": state.album,
        "source": state.source_app,
    }
    digest = hashlib.sha1(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    return f"spotify:{digest}"


def _is_playing(state: MediaState, *, gate: bool) -> bool:
    if not gate:
        return True
    return state.playback_status.upper() not in PAUSED_STATES


@dataclass
class AdDetector:
    """Debounce raw Spotify state into one :class:`AdEvent` per ad."""

    debounce_ms: int = 300
    ad_titles: tuple[str, ...] = field(default_factory=lambda: DEFAULT_AD_TITLES)
    ad_artists: tuple[str, ...] = field(default_factory=lambda: DEFAULT_AD_ARTISTS)
    title_pattern_heuristic: bool = True
    use_smtc_playback_gate: bool = True
    clock: Callable[[], float] = time.monotonic
    _active_identity: str | None = field(default=None, init=False)
    _last_emit: float | None = field(default=None, init=False)
    _force_ad: bool = field(default=False, init=False)
    _previous_state: MediaState | None = field(default=None, init=False)
    _latched_creative: str | None = field(default=None, init=False)
    _emitted_creative: str | None = field(default=None, init=False)

    @property
    def debounce_s(self) -> float:
        return max(0, self.debounce_ms) / 1000.0

    def matches(self, state: MediaState | None) -> bool:
        if state is None:
            return False

        window_explicit = is_ad_title(state.window_title, self.ad_titles)
        smtc_explicit = is_ad_title(state.title, self.ad_titles)
        creative = _creative_window_key(state)
        previous = self._previous_state
        previous_creative = (
            _creative_window_key(previous) if previous is not None else None
        )

        if window_explicit or smtc_explicit:
            # At the end of an ad the window returns to a normal track title while
            # SMTC can briefly keep the literal ad title. That is the tail of the
            # previous ad, not the start of a new one.
            stale_smtc_title = (
                smtc_explicit
                and not window_explicit
                and previous_creative is not None
                and creative is None
            )
            return not stale_smtc_title

        if not self.title_pattern_heuristic:
            return False
        if creative is None:
            return False
        if self._latched_creative == creative:
            # The ad window is still on screen while SMTC has caught up with the
            # creative. If SMTC now names the next song instead, the window is
            # merely lagging behind the end of the ad.
            folded_title = _fold(state.title)
            if not folded_title or _reports_ad_artist(state, self.ad_artists):
                return True
            return folded_title in creative or creative in folded_title
        pattern = _looks_like_ad_pattern(state, self.ad_artists)
        if not pattern:
            # The window entered a copy-shaped title from a normal track (or
            # moved to another creative) while SMTC already agrees with it.
            return previous is not None and previous_creative != creative
        if previous is None:
            return True
        if previous_creative == creative:
            # Same copy-shaped window as on the previous sample. Only SMTC moved,
            # which is how a stale ad window looks when the ad ends.
            return False
        if previous_creative is not None:
            # The window moved directly to a different creative (next ad slot).
            return True
        if _reports_ad_artist(state, self.ad_artists):
            return True
        # Both sources changed since the last sample and SMTC now names a new
        # track while the window still shows old ad copy: an ad ended between
        # samples (the window update is merely lagging behind).
        return _smtc_key(previous) == _smtc_key(state)

    def force_ad_once(self) -> None:
        """Treat the next playing state as an ad (used by ``test-ad``)."""
        self._force_ad = True

    def feed(self, state: MediaState | None) -> AdEvent | None:
        """Return an event exactly once when a new ad starts playing."""
        event = self._feed(state)
        self._previous_state = state
        if state is not None and _creative_window_key(state) is None:
            # Forget the latched ad creative once the window is back to normal.
            self._latched_creative = None
            self._emitted_creative = None
        return event

    def _feed(self, state: MediaState | None) -> AdEvent | None:
        if state is None or not _is_playing(
            state, gate=self.use_smtc_playback_gate
        ):
            return None

        forced = self._force_ad
        if not forced and not self.matches(state):
            self._active_identity = None
            self._latched_creative = None
            self._emitted_creative = None
            return None

        creative = _creative_window_key(state)
        if not forced and creative is not None:
            self._latched_creative = creative
            if creative == self._emitted_creative:
                # Same creative window already produced its event; SMTC metadata
                # catching up (or moving on) must not emit a second ad.
                return None

        identity = ad_identity(state)
        now = self.clock()
        if identity == self._active_identity:
            return None
        if self._last_emit is not None and now - self._last_emit < self.debounce_s:
            return None

        self._active_identity = identity
        self._last_emit = now
        self._force_ad = False
        if creative is not None:
            self._emitted_creative = creative
        return AdEvent(identity=identity, state=state, detected_at=now)

    def reset(self) -> None:
        self._active_identity = None
        self._last_emit = None
        self._force_ad = False
        self._previous_state = None
        self._latched_creative = None
        self._emitted_creative = None
