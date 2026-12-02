"""Install and uninstall the autostart / systemd integration."""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from pathlib import Path

log = logging.getLogger(__name__)

AUTOSTART_DIR = Path.home() / ".config" / "autostart"
AUTOSTART_FILE = AUTOSTART_DIR / "warpstream.desktop"
SYSTEMD_DIR = Path.home() / ".config" / "systemd" / "user"
SYSTEMD_FILE = SYSTEMD_DIR / "warpstream.service"
CONFIG_DIR = Path.home() / ".config" / "warpstream"
STATE_DIR = Path.home() / ".local" / "state" / "warpstream"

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
After=graphical-session.target
PartOf=graphical-session.target

[Service]
ExecStart={exec_line}
Restart=on-failure
RestartSec=3
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=graphical-session.target
"""


def _quote_exec_arg(arg: str) -> str:
    """Quote one Exec argument for both Desktop Entry and systemd unit files."""
    if not any(char in arg for char in ' \t\n"\'\\><~|&;$*?#()`'):
        return arg
    return '"' + arg.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _exec_line() -> str:
    return f"{_quote_exec_arg(sys.executable)} -m warpstream run"


def install_autostart() -> Path:
    AUTOSTART_DIR.mkdir(parents=True, exist_ok=True)
    AUTOSTART_FILE.write_text(DESKTOP_ENTRY.format(exec_line=_exec_line()), encoding="utf-8")
    log.info("Installed autostart entry: %s", AUTOSTART_FILE)
    return AUTOSTART_FILE


def install_systemd() -> Path:
    SYSTEMD_DIR.mkdir(parents=True, exist_ok=True)
    SYSTEMD_FILE.write_text(SYSTEMD_UNIT.format(exec_line=_exec_line()), encoding="utf-8")
    log.info("Installed systemd user unit: %s", SYSTEMD_FILE)

    systemctl = shutil.which("systemctl")
    if systemctl:
        subprocess.run([systemctl, "--user", "daemon-reload"], check=False)
        subprocess.run(
            [systemctl, "--user", "enable", "--now", "warpstream.service"], check=False
        )
        log.info("Enabled warpstream.service for the current user")
    else:
        log.warning("systemctl not found; enable the unit manually")
    return SYSTEMD_FILE


def uninstall(*, purge: bool = False) -> None:
    systemctl = shutil.which("systemctl")
    if SYSTEMD_FILE.exists():
        if systemctl:
            subprocess.run(
                [systemctl, "--user", "disable", "--now", "warpstream.service"],
                check=False,
            )
        SYSTEMD_FILE.unlink()
        if systemctl:
            subprocess.run([systemctl, "--user", "daemon-reload"], check=False)
        log.info("Removed %s", SYSTEMD_FILE)

    if AUTOSTART_FILE.exists():
        AUTOSTART_FILE.unlink()
        log.info("Removed %s", AUTOSTART_FILE)

    if purge:
        for path in (CONFIG_DIR, STATE_DIR):
            if path.exists():
                shutil.rmtree(path)
                log.info("Removed %s", path)
