from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from warpstream import spotify as spotify_module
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


def test_store_execution_alias_returns_the_per_user_alias(monkeypatch, tmp_path) -> None:
    alias = tmp_path / "Microsoft" / "WindowsApps" / "Spotify.exe"
    alias.parent.mkdir(parents=True)
    alias.write_bytes(b"")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    assert spotify_module._store_execution_alias(STORE_EXE) == alias


def test_store_execution_alias_is_none_when_alias_is_missing(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    assert spotify_module._store_execution_alias(STORE_EXE) is None


def test_launch_store_alias_starts_minimized(monkeypatch) -> None:
    calls = []

    def fake_popen(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(pid=123)

    monkeypatch.setattr(
        spotify_module, "_store_execution_alias", lambda executable: ALIAS_EXE
    )
    monkeypatch.setattr(spotify_module.subprocess, "Popen", fake_popen)

    assert spotify_module.launch_spotify(STORE_EXE) is not None
    args, kwargs = calls[0]
    assert args == [str(ALIAS_EXE), "--minimized"]
    assert kwargs["cwd"] == str(ALIAS_EXE.parent)


def test_launch_store_without_alias_uses_shell_activation(monkeypatch) -> None:
    calls = []

    def fake_popen(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(pid=123)

    monkeypatch.setattr(spotify_module, "_store_execution_alias", lambda executable: None)
    monkeypatch.setattr(spotify_module.subprocess, "Popen", fake_popen)

    assert spotify_module.launch_spotify(STORE_EXE) is not None
    assert calls[0][0] == [
        "explorer.exe",
        f"shell:AppsFolder\\{SPOTIFY_STORE_FAMILY}!Spotify",
    ]


def test_launch_classic_starts_minimized(monkeypatch) -> None:
    calls = []

    def fake_popen(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(pid=123)

    monkeypatch.setattr(spotify_module.subprocess, "Popen", fake_popen)

    assert spotify_module.launch_spotify(CLASSIC_EXE) is not None
    assert calls[0][0] == [str(CLASSIC_EXE), "--minimized"]
