from __future__ import annotations

import pytest

from warpstream.config import Config, ConfigError, load_config


def test_defaults() -> None:
    config = Config()
    assert config.spotify.launch_command == ["snap", "run", "spotify"]
    assert config.restart.fallback == "next"
    assert config.restore.backend == "auto"
    assert config.detection.ad_trackid_prefixes == ["/com/spotify/ad"]


def test_load_overrides(tmp_path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        """
        [restart]
        fallback = "wait"
        max_per_break = 5

        [detection]
        heuristics = true
        """,
        encoding="utf-8",
    )
    config = load_config(path)
    assert config.restart.fallback == "wait"
    assert config.restart.max_per_break == 5
    assert config.detection.heuristics is True


def test_unknown_option(tmp_path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[restart]\nbogus = 1\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="Unknown option"):
        load_config(path)


def test_unknown_section(tmp_path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[bogus]\nx = 1\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="Unknown section"):
        load_config(path)


def test_invalid_type(tmp_path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[restart]\nmax_per_break = "three"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="must be an integer"):
        load_config(path)


def test_invalid_fallback(tmp_path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[restart]\nfallback = "explode"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="fallback"):
        load_config(path)


def test_launch_command_must_be_a_list(tmp_path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[spotify]\nlaunch_command = "snap run spotify"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="list of strings"):
        load_config(path)


def test_empty_launch_command_is_rejected(tmp_path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[spotify]\nlaunch_command = []\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="must not be empty"):
        load_config(path)
