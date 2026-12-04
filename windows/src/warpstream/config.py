"""Configuration loading and validation for the Windows port."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any

APP_DATA = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
LOCAL_APP_DATA = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))

DEFAULT_CONFIG_PATH = APP_DATA / "warpstream" / "config.toml"
DEFAULT_STATE_DIR = LOCAL_APP_DATA / "warpstream"
DEFAULT_LOG_FILE = DEFAULT_STATE_DIR / "warpstream.log"

FALLBACK_POLICIES = {"next", "wait", "none", "mute"}
LOG_LEVELS = {"debug", "info", "warning", "error", "critical"}
INSTALL_METHODS = {"task", "startup-folder"}


class ConfigError(ValueError):
    """Raised when the configuration file is invalid."""


@dataclass
class SpotifyConfig:
    executable: str = ""
    quit_timeout_s: float = 4.0
    startup_timeout_s: float = 15.0


@dataclass
class DetectionConfig:
    poll_interval_s: float = 0.5
    debounce_ms: int = 300
    ad_titles: list[str] = field(
        default_factory=lambda: ["Advertisement", "Ad", "Advert"]
    )
    ad_artists: list[str] = field(default_factory=lambda: ["Spotify"])
    use_smtc_playback_gate: bool = True
    title_pattern_heuristic: bool = True
    log_raw_metadata: bool = False


@dataclass
class RestartConfig:
    max_per_break: int = 3
    max_per_hour: int = 20
    cooldown_s: float = 15.0
    fallback: str = "next"


@dataclass
class RestoreConfig:
    enabled: bool = True
    restore_focus: bool = True
    restore_window_state: bool = True
    # The public IVirtualDesktopManager API only moves windows owned by the caller,
    # so Spotify's window cannot be moved on current Windows builds. The attempt is
    # kept as an opt-in for future Windows versions or owned windows.
    restore_virtual_desktop: bool = False
    focus_restore_attempts: int = 5


@dataclass
class AudioConfig:
    mute_during_restart: bool = False
    mute_fallback: bool = True
    mute_only: bool = False


@dataclass
class InstallConfig:
    method: str = "task"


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
    install: InstallConfig = field(default_factory=InstallConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)


def expand_path(value: str | Path) -> Path:
    """Expand ``~`` and Windows ``%VARS%`` in a path."""
    return Path(os.path.expandvars(str(value))).expanduser()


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
    if config.spotify.quit_timeout_s <= 0:
        raise ConfigError("spotify.quit_timeout_s must be positive")
    if config.spotify.startup_timeout_s <= 0:
        raise ConfigError("spotify.startup_timeout_s must be positive")
    if config.detection.poll_interval_s <= 0:
        raise ConfigError("detection.poll_interval_s must be positive")
    if config.detection.debounce_ms < 0:
        raise ConfigError("detection.debounce_ms must be zero or positive")
    if not config.detection.ad_titles:
        raise ConfigError("detection.ad_titles must not be empty")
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
    if config.restore.focus_restore_attempts < 1:
        raise ConfigError("restore.focus_restore_attempts must be >= 1")
    if config.install.method not in INSTALL_METHODS:
        raise ConfigError(f"install.method must be one of {sorted(INSTALL_METHODS)}")
    if config.logging.level.lower() not in LOG_LEVELS:
        raise ConfigError(f"logging.level must be one of {sorted(LOG_LEVELS)}")


def load_config(path: str | Path | None = None) -> Config:
    """Load ``path`` (or the default location) and return a validated config."""
    config = Config()
    config_path = expand_path(path) if path else DEFAULT_CONFIG_PATH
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
# WarpStream for Windows
# Copy to %APPDATA%\\warpstream\\config.toml and edit as needed.

[spotify]
# Empty means auto-detect (classic installer, Microsoft Store, or running process).
executable = ""
quit_timeout_s = 4.0
startup_timeout_s = 15.0

[detection]
poll_interval_s = 0.5
debounce_ms = 300
# Spotify's window title is the primary ad signal. Add localized titles here.
ad_titles = ["Advertisement", "Ad", "Advert"]
# SMTC reports these as the artist for ad creatives on some builds.
ad_artists = ["Spotify"]
use_smtc_playback_gate = true
# Catches ad creatives like "Listen to music, ad-free." that replace the
# "Artist - Track" window title without using the word "Advertisement".
title_pattern_heuristic = true
log_raw_metadata = false

[restart]
max_per_break = 3
max_per_hour = 20
cooldown_s = 15
# "next" sends Next when a restart did not clear the ad.
# "wait" leaves the ad playing and suppresses further attempts.
# "none" only logs. "mute" mutes Spotify for the ad.
fallback = "next"

[restore]
enabled = true
restore_focus = true
restore_window_state = true
# Windows only lets a process move its own windows between virtual desktops, so
# this cannot move Spotify and is off by default. It is kept as a best-effort
# opt-in for future Windows versions.
restore_virtual_desktop = false
focus_restore_attempts = 5

[audio]
mute_during_restart = false
# If skipping fails or the loop guard denies a restart, mute the ad instead.
mute_fallback = true
# Skip restarts entirely and just mute ads.
mute_only = false

[install]
method = "task"

[logging]
level = "info"
file = "%LOCALAPPDATA%/warpstream/warpstream.log"
"""
