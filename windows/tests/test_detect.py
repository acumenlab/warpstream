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


def test_detector_emits_once_when_ad_window_precedes_smtc_and_smtc_catches_up() -> None:
    now = [100.0]
    detector = AdDetector(debounce_ms=300, clock=lambda: now[0])
    assert detector.feed(
        media(title="Old Song", artist="Old Artist", window_title="Old Artist - Old Song")
    ) is None

    ad_start = media(
        title="Old Song",
        artist="Old Artist",
        window_title="Everywhere you want to be.",
    )
    first = detector.feed(ad_start)
    assert first is not None

    now[0] += 1.0
    steady_ad = media(
        title="Everywhere you want to be.",
        artist="Visa",
        window_title="Everywhere you want to be.",
    )
    assert detector.matches(steady_ad)
    assert detector.feed(steady_ad) is None


def test_detector_ignores_stale_ad_window_after_smtc_moves_to_next_track() -> None:
    now = [100.0]
    detector = AdDetector(debounce_ms=0, clock=lambda: now[0])
    assert detector.feed(
        media(title="Old Song", artist="Old Artist", window_title="Old Artist - Old Song")
    ) is None

    ad_start = media(
        title="Old Song",
        artist="Old Artist",
        window_title="Everywhere you want to be.",
    )
    assert detector.feed(ad_start) is not None

    now[0] += 1.0
    steady_ad = media(
        title="Everywhere you want to be.",
        artist="Visa",
        window_title="Everywhere you want to be.",
    )
    assert detector.feed(steady_ad) is None

    now[0] += 1.0
    ad_ending = media(
        title="Next Song",
        artist="Next Artist",
        window_title="Everywhere you want to be.",
    )
    assert not detector.matches(ad_ending)
    assert detector.feed(ad_ending) is None


def test_detector_ignores_stale_ad_window_if_ad_start_was_missed() -> None:
    detector = AdDetector(debounce_ms=0)
    assert detector.feed(media()) is None

    # The brief ad-start mismatch was missed; the next sample is the stale ad window
    # with SMTC already reporting the new song.
    ad_ending = media(
        title="Next Song",
        artist="Next Artist",
        window_title="Listen to music, ad-free.",
    )
    assert not detector.matches(ad_ending)
    assert detector.feed(ad_ending) is None


def test_detector_detects_third_party_ad_when_smtc_already_caught_up() -> None:
    detector = AdDetector(debounce_ms=0)
    assert detector.feed(
        media(title="Song", artist="Artist", window_title="Artist - Song")
    ) is None

    # The brief window-before-SMTC mismatch was missed, but the creative-shaped
    # window is still on screen while SMTC already shows the advertiser.
    steady_ad = media(
        title="Everything you want to hear.",
        artist="Some Advertiser",
        window_title="Everything you want to hear.",
    )
    assert detector.matches(steady_ad)
    assert detector.feed(steady_ad) is not None

    ad_ending = media(
        title="Next Song",
        artist="Next Artist",
        window_title="Everything you want to hear.",
    )
    assert detector.feed(ad_ending) is None


def test_detector_still_emits_spotify_ad_after_smtc_catches_up() -> None:
    detector = AdDetector(debounce_ms=0)
    assert detector.feed(media()) is None

    caught_up = media(
        title="Listen to music, ad-free.",
        artist="Spotify",
        window_title="Listen to music, ad-free.",
    )
    assert detector.feed(caught_up) is not None


def test_detector_ignores_stale_smtc_ad_title_after_window_returns_to_song() -> None:
    detector = AdDetector(debounce_ms=0)
    assert detector.feed(media()) is None

    ad = media(
        title="Advertisement",
        artist="Spotify",
        window_title="Advertisement",
    )
    assert detector.feed(ad) is not None

    ad_ending = media(
        title="Advertisement",
        artist="Spotify",
        window_title="Artist - Next Song",
    )
    assert detector.feed(ad_ending) is None
