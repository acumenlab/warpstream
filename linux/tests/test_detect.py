from __future__ import annotations

from warpstream.detect import AdDetector, ad_identity, is_ad, normalize_metadata


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


TRACK = {
    "mpris:trackid": "/com/spotify/track/4Cf79mYekC12YWNw13Va8r",
    "xesam:url": "https://open.spotify.com/track/4Cf79mYekC12YWNw13Va8r",
    "xesam:title": "A Song",
    "xesam:artist": ["An Artist"],
    "xesam:album": "An Album",
}

AD = {
    "mpris:trackid": "/com/spotify/ad/5fd0e8157e2048188f93c6c8a41c915b",
    "xesam:url": "https://open.spotify.com/ad/5fd0e8157e2048188f93c6c8a41c915b",
    "xesam:title": "Advertisement",
    "xesam:artist": ["Spotify"],
    "mpris:length": 30_000_000,
}

AD_URL_ONLY = {
    "mpris:trackid": "/com/spotify/track/something",
    "xesam:url": "https://open.spotify.com/ad/abc123",
}

AD_TRACKID_ONLY = {
    "mpris:trackid": "/com/spotify/ad/abc123",
    "xesam:url": "https://open.spotify.com/track/something",
}


def test_track_is_not_an_ad() -> None:
    assert not is_ad(TRACK)


def test_ad_trackid_is_detected() -> None:
    assert is_ad(AD_TRACKID_ONLY)


def test_ad_url_is_detected() -> None:
    assert is_ad(AD_URL_ONLY)


def test_both_fields_is_detected() -> None:
    assert is_ad(AD)


def test_artist_named_spotify_is_not_an_ad_by_default() -> None:
    metadata = {
        "mpris:trackid": "/com/spotify/track/xyz",
        "xesam:url": "https://open.spotify.com/track/xyz",
        "xesam:title": "Spotify",
        "xesam:artist": ["Spotify"],
        "xesam:album": "Some Album",
    }
    assert not is_ad(metadata)


def test_heuristics_can_be_enabled() -> None:
    metadata = {
        "mpris:trackid": "/com/spotify/track/xyz",
        "xesam:url": "https://open.spotify.com/track/xyz",
        "xesam:title": "Advertisement",
        "xesam:artist": ["Spotify"],
    }
    assert not is_ad(metadata)
    assert is_ad(metadata, heuristics=True)


def test_identity_prefers_trackid() -> None:
    assert ad_identity(AD) == AD["mpris:trackid"]


def test_normalize_unwraps_variants() -> None:
    from dbus_next import Variant

    metadata = {
        "mpris:trackid": Variant("s", "/com/spotify/ad/1"),
        "xesam:artist": Variant("as", ["Spotify"]),
    }
    plain = normalize_metadata(metadata)
    assert plain == {
        "mpris:trackid": "/com/spotify/ad/1",
        "xesam:artist": ["Spotify"],
    }


def test_detector_matches_uses_configured_patterns() -> None:
    detector = AdDetector(trackid_prefixes=["/com/spotify/track/"], url_markers=[])
    assert detector.matches(TRACK)
    assert not detector.matches(AD)


def test_force_ad_once_treats_a_track_as_an_ad() -> None:
    detector = AdDetector()
    detector.force_ad_once()

    event = detector.feed(TRACK, "Playing")

    assert event is not None
    assert event.identity == TRACK["mpris:trackid"]
    assert detector.feed(TRACK, "Playing") is None


def test_force_ad_once_waits_for_playing() -> None:
    detector = AdDetector()
    detector.force_ad_once()

    assert detector.feed(TRACK, "Paused") is None
    assert detector.feed(TRACK, "Playing") is not None


def test_detector_emits_once_per_ad() -> None:
    clock = Clock()
    detector = AdDetector(clock=clock)
    assert detector.feed(TRACK, "Playing") is None
    event = detector.feed(AD, "Playing")
    assert event is not None
    assert event.identity == AD["mpris:trackid"]
    assert detector.feed(AD, "Playing") is None


def test_detector_rearms_after_a_track() -> None:
    clock = Clock()
    detector = AdDetector(clock=clock)
    assert detector.feed(AD, "Playing") is not None
    assert detector.feed(TRACK, "Playing") is None
    clock.advance(1)
    assert detector.feed(AD, "Playing") is not None


def test_detector_ignores_paused_ads() -> None:
    detector = AdDetector()
    assert detector.feed(AD, "Paused") is None


def test_detector_debounces_rapid_changes() -> None:
    clock = Clock()
    detector = AdDetector(debounce_ms=200, clock=clock)
    assert detector.feed(AD, "Playing") is not None
    detector.feed(TRACK, "Playing")
    clock.advance(0.05)
    assert detector.feed(AD, "Playing") is None
    clock.advance(0.2)
    assert detector.feed(AD, "Playing") is not None
