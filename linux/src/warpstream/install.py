"""Install and uninstall the systemd user service / autostart entry."""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from pathlib import Path

from .config import DEFAULT_CONFIG_PATH, DEFAULT_STATE_DIR

log = logging.getLogger(__name__)

CONFIG_HOME = DEFAULT_CONFIG_PATH.parent.parent
CONFIG_DIR = DEFAULT_CONFIG_PATH.parent
STATE_DIR = DEFAULT_STATE_DIR
AUTOSTART_DIR = CONFIG_HOME / "autostart"
AUTOSTART_FILE = AUTOSTART_DIR / "warpstream.desktop"
SYSTEMD_DIR = CONFIG_HOME / "systemd" / "user"
SYSTEMD_FILE = SYSTEMD_DIR / "warpstream.service"
SYSTEMD_WANTS_LINK = SYSTEMD_DIR / "graphical-session.target.wants" / "warpstream.service"
SERVICE_NAME = "warpstream.service"

DESKTOP_ENTRY = """\
[Desktop Entry]
Type=Application
Name=WarpStream
Comment=Skip Spotify ads by restarting playback
Exec={exec_line}
Terminal=false
X-GNOME-Autostart-enabled=true
"""

SYSTEMD_UNIT = """\
[Unit]
Description=WarpStream ad skipper
Documentation=https://github.com/aryanacumen/warpstream
After=graphical-session.target
PartOf=graphical-session.target
StartLimitIntervalSec=60
StartLimitBurst=10

[Service]
Type=simple
ExecStart={exec_line}
Restart=on-failure
RestartSec=3
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=graphical-session.target
"""


def _quote_exec_arg(arg: str) -> str:
    """Quote one Exec argument for both Desktop Entry and systemd unit files."""
    if not any(char in arg for char in ' \t\n"\'\\><~|&;$*?#()`%'):
        return arg
    escaped = arg.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'"{escaped}"'


def _exec_line() -> str:
    return f"{_quote_exec_arg(sys.executable)} -m warpstream run"


def _systemctl() -> str | None:
    return shutil.which("systemctl")


def _run_systemctl(*args: str) -> int:
    systemctl = _systemctl()
    if systemctl is None:
        return 1
    result = subprocess.run(
        [systemctl, "--user", *args],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        if detail:
            log.debug("systemctl --user %s failed: %s", " ".join(args), detail)
    return result.returncode


def _remove_systemd() -> None:
    """Stop, disable, and remove the user service if it is present."""
    systemctl = _systemctl()
    if systemctl is not None:
        _run_systemctl("disable", "--now", SERVICE_NAME)
        _run_systemctl("reset-failed", SERVICE_NAME)

    for path in (SYSTEMD_FILE, SYSTEMD_WANTS_LINK):
        if path.exists() or path.is_symlink():
            path.unlink()
            log.info("Removed %s", path)

    if systemctl is not None:
        _run_systemctl("daemon-reload")


def _remove_autostart() -> None:
    if AUTOSTART_FILE.exists():
        AUTOSTART_FILE.unlink()
        log.info("Removed %s", AUTOSTART_FILE)


def install_autostart() -> Path:
    """Install a desktop autostart entry (used when systemd is unavailable)."""
    if SYSTEMD_FILE.exists() or _systemctl() is not None:
        _remove_systemd()

    AUTOSTART_DIR.mkdir(parents=True, exist_ok=True)
    AUTOSTART_FILE.write_text(DESKTOP_ENTRY.format(exec_line=_exec_line()), encoding="utf-8")
    log.info("Installed autostart entry: %s", AUTOSTART_FILE)
    return AUTOSTART_FILE


def install_systemd() -> Path:
    """Install and start the systemd user service."""
    _remove_autostart()

    SYSTEMD_DIR.mkdir(parents=True, exist_ok=True)
    SYSTEMD_FILE.write_text(SYSTEMD_UNIT.format(exec_line=_exec_line()), encoding="utf-8")
    log.info("Installed systemd user unit: %s", SYSTEMD_FILE)

    if _systemctl() is None:
        log.warning("systemctl not found; the unit was written but not enabled")
        return SYSTEMD_FILE

    _run_systemctl("daemon-reload")
    if _run_systemctl("enable", SERVICE_NAME) != 0:
        log.warning("Could not enable %s", SERVICE_NAME)
    if _run_systemctl("restart", SERVICE_NAME) != 0:
        log.warning(
            "Could not start %s; run `systemctl --user status %s`",
            SERVICE_NAME,
            SERVICE_NAME,
        )
    else:
        log.info("Started %s", SERVICE_NAME)
    return SYSTEMD_FILE


def install(method: str = "systemd") -> str:
    """Install the requested integration and return the method actually used."""
    if method == "autostart":
        install_autostart()
        return "autostart"
    if method != "systemd":
        raise ValueError(f"Unknown install method: {method}")

    if _systemctl() is None:
        log.warning("systemctl is not available; falling back to a desktop autostart entry")
        install_autostart()
        return "autostart"

    install_systemd()
    return "systemd"


def uninstall(*, purge: bool = False) -> None:
    # Always try to stop/disable the service, even if the unit file was already
    # deleted or replaced. This prevents an orphaned daemon after uninstall.
    _remove_systemd()
    _remove_autostart()

    if purge:
        for path in (CONFIG_DIR, STATE_DIR):
            if path.exists():
                shutil.rmtree(path)
                log.info("Removed %s", path)
