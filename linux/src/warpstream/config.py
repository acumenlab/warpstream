"""Configuration loading and validation."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "warpstream" / "config.toml"
DEFAULT_STATE_DIR = Path.home() / ".local" / "state" / "warpstream"
DEFAULT_LOG_FILE = DEFAULT_STATE_DIR / "warpstream.log"

FALLBACK_POLICIES = {"next", "wait", "none"}
BACKENDS = {"auto", "gnome", "x11", "noop"}
LOG_LEVELS = {"debug", "info", "warning", "error"}


class ConfigError(ValueError):
    """Raised when the configuration file is invalid."""


@dataclass
class SpotifyConfig:
    launch_command: list[str] = field(default_factory=lambda: ["snap", "run", "spotify"])
    quit_timeout_s: float = 4.0
    startup_timeout_s: float = 15.0


@dataclass
class DetectionConfig:
    poll_interval_s: float = 1.0
    debounce_ms: int = 200
    ad_trackid_prefixes: list[str] = field(default_factory=lambda: ["/com/spotify/ad"])
    ad_url_markers: list[str] = field(default_factory=lambda: ["/ad/"])
    heuristics: bool = False
    min_ad_length_s: int = 5
    max_ad_length_s: int = 120


@dataclass
class RestartConfig:
    max_per_break: int = 3
    max_per_hour: int = 20
    cooldown_s: float = 15.0
    fallback: str = "next"


@dataclass
class RestoreConfig:
    enabled: bool = True
    backend: str = "auto"
    restore_focus: bool = True
    restore_workspace: bool = True
    restore_sticky: bool = True


@dataclass
class AudioConfig:
    mute_during_restart: bool = False


@dataclass
class LoggingConfig:
    level: str = "info"
    file: str = str(DEFAULT_LOG_FILE)


@dataclass
class Config:
    spotify: SpotifyConfig = field(default_factory=SpotifyConfig)
    detection: DetectionConfig = field(default_factory=DetectionConfig)
    restart: RestartConfig = field(default_factory=RestartConfig)
    restore: RestoreConfig = field(default_factory=RestoreConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)


def _coerce(section: str, key: str, current: Any, value: Any) -> Any:
    label = f"{section}.{key}"
    if isinstance(current, bool):
        if not isinstance(value, bool):
            raise ConfigError(f"{label} must be true or false")
        return value
    if isinstance(current, int):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"{label} must be an integer")
        return value
    if isinstance(current, float):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"{label} must be a number")
        return float(value)
    if isinstance(current, str):
        if not isinstance(value, str):
            raise ConfigError(f"{label} must be a string")
        return value
    if isinstance(current, list):
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ConfigError(f"{label} must be a list of strings")
        return list(value)
    return value


def _apply(target: Any, data: dict[str, Any], section: str) -> None:
    valid = {item.name: item for item in fields(target)}
    for key, value in data.items():
        if key not in valid:
            raise ConfigError(f"Unknown option {section}.{key}")
        current = getattr(target, key)
        if is_dataclass(current):
            if not isinstance(value, dict):
                raise ConfigError(f"[{section}.{key}] must be a table")
            _apply(current, value, f"{section}.{key}")
        else:
            setattr(target, key, _coerce(section, key, current, value))


def _validate(config: Config) -> None:
    if not config.spotify.launch_command:
        raise ConfigError("spotify.launch_command must not be empty")
    if config.spotify.quit_timeout_s <= 0:
        raise ConfigError("spotify.quit_timeout_s must be positive")
    if config.spotify.startup_timeout_s <= 0:
        raise ConfigError("spotify.startup_timeout_s must be positive")
    if config.detection.poll_interval_s <= 0:
        raise ConfigError("detection.poll_interval_s must be positive")
    if config.detection.debounce_ms < 0:
        raise ConfigError("detection.debounce_ms must be zero or positive")
    if not config.detection.ad_trackid_prefixes:
        raise ConfigError("detection.ad_trackid_prefixes must not be empty")
    if not config.detection.ad_url_markers:
        raise ConfigError("detection.ad_url_markers must not be empty")
    if config.detection.min_ad_length_s < 0:
        raise ConfigError("detection.min_ad_length_s must be zero or positive")
    if config.detection.max_ad_length_s < config.detection.min_ad_length_s:
        raise ConfigError("detection.max_ad_length_s must be >= min_ad_length_s")
    if config.restart.max_per_break < 0:
        raise ConfigError("restart.max_per_break must be zero or positive")
    if config.restart.max_per_hour < 0:
        raise ConfigError("restart.max_per_hour must be zero or positive")
    if config.restart.cooldown_s < 0:
        raise ConfigError("restart.cooldown_s must be zero or positive")
    if config.restart.fallback not in FALLBACK_POLICIES:
        raise ConfigError(
            f"restart.fallback must be one of {sorted(FALLBACK_POLICIES)}"
        )
    if config.restore.backend not in BACKENDS:
        raise ConfigError(f"restore.backend must be one of {sorted(BACKENDS)}")
    if config.logging.level.lower() not in LOG_LEVELS:
        raise ConfigError(f"logging.level must be one of {sorted(LOG_LEVELS)}")


def load_config(path: str | Path | None = None) -> Config:
    """Load ``path`` (or the default location) and return a validated config."""
    config = Config()
    config_path = Path(path).expanduser() if path else DEFAULT_CONFIG_PATH
    if config_path.exists():
        with config_path.open("rb") as handle:
            try:
                data = tomllib.load(handle)
            except tomllib.TOMLDecodeError as exc:
                raise ConfigError(f"Invalid TOML in {config_path}: {exc}") from exc
        for section, values in data.items():
            if not hasattr(config, section):
                raise ConfigError(f"Unknown section [{section}]")
            if not isinstance(values, dict):
                raise ConfigError(f"[{section}] must be a table")
            _apply(getattr(config, section), values, section)
    _validate(config)
    return config


EXAMPLE_CONFIG = """\
# WarpStream configuration
# Copy to ~/.config/warpstream/config.toml and edit as needed.

[spotify]
# snap:    ["snap", "run", "spotify"]
# flatpak: ["flatpak", "run", "com.spotify.Client"]
# native:  ["spotify"]
launch_command = ["snap", "run", "spotify"]
quit_timeout_s = 4.0
startup_timeout_s = 15.0

[detection]
poll_interval_s = 1.0
debounce_ms = 200
ad_trackid_prefixes = ["/com/spotify/ad"]
ad_url_markers = ["/ad/"]
heuristics = false
min_ad_length_s = 5
max_ad_length_s = 120

[restart]
max_per_break = 3
max_per_hour = 20
cooldown_s = 15
# "next" sends MPRIS Next when a restart did not clear the ad.
# "wait" leaves the ad playing and suppresses further attempts.
# "none" only logs.
fallback = "next"

[restore]
enabled = true
# "auto" prefers GNOME (Window Calls), then X11 (wmctrl), then no-op.
backend = "auto"
restore_focus = true
restore_workspace = true
restore_sticky = true

[audio]
mute_during_restart = false

[logging]
level = "info"
file = "~/.local/state/warpstream/warpstream.log"
"""
