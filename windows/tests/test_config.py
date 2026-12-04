from __future__ import annotations

from pathlib import Path

import pytest

from warpstream.config import EXAMPLE_CONFIG, ConfigError, load_config


def test_defaults(tmp_path: Path, monkeypatch) -> None:
    from warpstream import config as config_module

    monkeypatch.setattr(config_module, "DEFAULT_CONFIG_PATH", tmp_path / "missing.toml")
    config = load_config()
    assert config.detection.poll_interval_s == 0.5
    assert config.restart.fallback == "next"
    assert config.install.method == "task"
    assert config.audio.mute_fallback is True
    assert config.audio.mute_only is False
    assert config.detection.title_pattern_heuristic is True
    assert config.detection.ad_artists == ["Spotify"]
    assert config.restore.restore_virtual_desktop is False


def test_load_overrides(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        """
[spotify]
executable = "C:/Spotify/Spotify.exe"
quit_timeout_s = 2

[restart]
fallback = "mute"

[install]
method = "startup-folder"
""",
        encoding="utf-8",
    )
    config = load_config(path)
    assert config.spotify.executable == "C:/Spotify/Spotify.exe"
    assert config.spotify.quit_timeout_s == 2.0
    assert config.restart.fallback == "mute"
    assert config.install.method == "startup-folder"


def test_unknown_option_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[detection]\nnot_a_real_option = true\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_example_config_is_valid(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    config = load_config(path)
    assert config.detection.ad_titles
