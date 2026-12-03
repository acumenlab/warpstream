from __future__ import annotations

from pathlib import Path

from warpstream.spotify import (
    SPOTIFY_STORE_FAMILY,
    SpotifyProcess,
    _is_launcher,
    is_store_app,
    store_aumid,
)

STORE_EXE = Path(
    r"C:\Program Files\WindowsApps"
    r"\SpotifyAB.SpotifyMusic_1.311.2657.0_x64__zpdnekdrzrea0\Spotify.exe"
)
CLASSIC_EXE = Path(r"C:\Users\someone\AppData\Roaming\Spotify\Spotify.exe")
ALIAS_EXE = Path(r"C:\Users\someone\AppData\Local\Microsoft\WindowsApps\Spotify.exe")


def test_store_aumid_from_package_path() -> None:
    assert store_aumid(STORE_EXE) == "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"


def test_store_aumid_from_execution_alias() -> None:
    assert store_aumid(ALIAS_EXE) == f"{SPOTIFY_STORE_FAMILY}!Spotify"


def test_classic_install_has_no_aumid() -> None:
    assert store_aumid(CLASSIC_EXE) is None
    assert not is_store_app(CLASSIC_EXE)
    assert is_store_app(STORE_EXE)


def test_launcher_is_not_a_candidate_app_process() -> None:
    launcher = SpotifyProcess(
        pid=1,
        name="spotifylauncher.exe",
        exe=str(STORE_EXE.with_name("SpotifyLauncher.exe")),
        cmdline=("SpotifyLauncher.exe",),
    )
    app = SpotifyProcess(pid=2, name="spotify.exe", exe=str(STORE_EXE), cmdline=())
    assert _is_launcher(launcher)
    assert not _is_launcher(app)
