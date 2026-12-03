from __future__ import annotations

from warpstream.detect import AdDetector, MediaState, ad_identity, is_ad, is_ad_title


def media(
    *,
    title: str = "Song",
    artist: str = "Artist",
    album: str = "Album",
    status: str = "PLAYING",
    window_title: str = "Artist - Song",
) -> MediaState:
    return MediaState(
        title=title,
        artist=artist,
        album=album,
        playback_status=status,
        source_app="Spotify.exe",
        window_title=window_title,
    )


def test_ad_title_exact_and_prefixed() -> None:
    assert is_ad_title("Advertisement")
    assert is_ad_title("advertisement")
    assert is_ad_title("Advertisement - 1 of 3")
    assert is_ad_title("Advertisement • 2 of 3")
    assert is_ad_title("Advert: sponsor")
    assert not is_ad_title("Artist - Song")


def test_ad_title_custom_localized_pattern() -> None:
    assert is_ad_title("Werbung", ["Werbung"])
    assert not is_ad_title("Werbung", ["Advertisement"])


def test_window_title_is_primary_signal_even_when_smtc_is_stale() -> None:
    state = media(title="Previous Song", window_title="Advertisement")
    assert is_ad(state)


def test_smtc_title_is_used_when_window_title_is_static() -> None:
    state = media(
        title="Advertisement",
        artist="",
        window_title="Spotify Free",
    )
    assert is_ad(state)


def test_ad_creative_shape_is_detected_before_smtc_updates() -> None:
    # Observed on the Microsoft Store build: the window title becomes marketing copy
    # while SMTC still reports the previous track.
    state = media(
        title="Lose Control (Stripped)",
        artist="Travis Bolt",
        window_title="Listen to music, ad-free.",
    )
    assert is_ad(state)


def test_ad_creative_is_detected_via_spotify_artist() -> None:
    state = media(
        title="Listen to music, ad-free.",
        artist="Spotify",
        window_title="Listen to music, ad-free.",
    )
    assert is_ad(state)


def test_song_shape_is_not_flagged() -> None:
    state = media(
        title="Lose Control",
        artist="Travis Bolt",
        window_title="Travis Bolt - Lose Control",
    )
    assert not is_ad(state)


def test_title_only_track_matching_smtc_is_not_flagged() -> None:
    state = media(title="Episode 12", artist="Some Show", window_title="Episode 12")
    assert not is_ad(state)


def test_title_variant_is_not_flagged() -> None:
    # A remaster/feat. suffix should not make an ordinary playing track look like an ad.
    state = media(
        title="Lose Control",
        artist="Travis Bolt",
        window_title="Lose Control (Remastered)",
    )
    assert not is_ad(state)


def test_heuristic_can_be_disabled() -> None:
    state = media(
        title="Lose Control",
        artist="Travis Bolt",
        window_title="Listen to music, ad-free.",
    )
    assert not is_ad(state, title_pattern_heuristic=False)


def test_paused_spottiify_title_does_not_fire() -> None:
    detector = AdDetector(debounce_ms=0)
    state = media(title="Spotify Free", window_title="Spotify Free", status="PAUSED")
    assert detector.feed(state) is None


def test_detector_emits_once_per_new_ad() -> None:
    detector = AdDetector(debounce_ms=0)
    state = media(window_title="Advertisement")
    first = detector.feed(state)
    assert first is not None
    assert detector.feed(state) is None

    normal = media(window_title="Artist - Song")
    assert detector.feed(normal) is None
    second = detector.feed(state)
    assert second is not None


def test_debounce_blocks_a_rapid_second_identity() -> None:
    now = [100.0]
    detector = AdDetector(debounce_ms=500, clock=lambda: now[0])
    first = detector.feed(media(window_title="Advertisement"))
    assert first is not None
    now[0] += 0.1
    second = detector.feed(media(window_title="Advert"))
    assert second is None


def test_force_ad_once() -> None:
    detector = AdDetector(debounce_ms=0)
    detector.force_ad_once()
    event = detector.feed(media(window_title="Artist - Song"))
    assert event is not None
    assert detector.feed(media(window_title="Artist - Song")) is None


def test_identity_is_stable() -> None:
    state = media()
    assert ad_identity(state) == ad_identity(state)
    assert ad_identity(state) != ad_identity(
        media(title="Other", window_title="Artist - Other")
    )
