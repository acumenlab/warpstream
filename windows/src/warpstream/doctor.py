"""Environment checks for ``warpstream doctor``."""

from __future__ import annotations

import asyncio
import ctypes
import platform
import sys
from pathlib import Path

from . import install, spotify, windows_api
from .config import DEFAULT_CONFIG_PATH, DEFAULT_STATE_DIR, Config
from .smtc import SmtcClient


def _import_check(module: str) -> tuple[str, bool, str]:
    try:
        __import__(module)
        return module, True, "installed"
    except Exception as exc:  # noqa: BLE001
        return module, False, str(exc)


def _smtc_check() -> tuple[str, bool, str]:
    async def read():
        client = SmtcClient()
        await client.connect()
        return await client.read()

    try:
        state = asyncio.run(read())
    except Exception as exc:  # noqa: BLE001
        return "SMTC Spotify session", False, str(exc)
    if state is None:
        return (
            "SMTC Spotify session",
            True,
            "not detected (start Spotify and play something)",
        )
    return (
        "SMTC Spotify session",
        True,
        f"{state.source_app or 'Spotify'}: {state.playback_status}",
    )


def _desktop_check() -> tuple[str, bool, str]:
    window = spotify.main_window()
    if window is None:
        return ("Virtual desktop", True, "Spotify is not running")
    try:
        desktop_id = windows_api.get_window_desktop_id(window.hwnd)
    except Exception as exc:  # noqa: BLE001
        return ("Virtual desktop", False, str(exc))
    if desktop_id is None:
        return (
            "Virtual desktop",
            False,
            "could not read Spotify's desktop (desktop restoration will be skipped)",
        )

    try:
        can_move = windows_api.can_move_window_to_desktop(window.hwnd)
    except Exception as exc:  # noqa: BLE001
        can_move = None
        detail = f"{desktop_id.hex()} (move probe failed: {exc})"
    else:
        if can_move is True:
            detail = f"{desktop_id.hex()} (cross-process move supported)"
        elif can_move is False:
            detail = f"{desktop_id.hex()} (Windows says this window cannot move)"
        else:
            detail = (
                f"{desktop_id.hex()} (cross-process move unavailable; requires "
                "Windows 11 24H2+)"
            )
    return ("Virtual desktop", True, detail)


def run_checks(config: Config) -> list[tuple[str, bool, str]]:
    checks: list[tuple[str, bool, str]] = []
    checks.append(
        (
            "Python >= 3.11",
            sys.version_info >= (3, 11),
            sys.version.split()[0],
        )
    )
    checks.append(("Windows", sys.platform == "win32", platform.platform()))
    checks.extend(
        [
            _import_check("win32gui"),
            _import_check("psutil"),
            _import_check("pycaw"),
            _import_check("winsdk"),
        ]
    )

    try:
        is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        is_admin = False
    checks.append(
        (
            "Admin-free mode",
            True,
            "elevated (not required)" if is_admin else "standard user",
        )
    )

    executable = spotify.resolve_executable(config.spotify.executable)
    checks.append(
        (
            "Spotify executable",
            executable is not None,
            str(executable) if executable else "not found (classic or Microsoft Store)",
        )
    )
    pid = spotify.find_main_pid()
    checks.append(
        (
            "Spotify process",
            True,
            f"pid {pid}" if pid else "not running (starts when you open it)",
        )
    )
    checks.append(_smtc_check())
    checks.append(_desktop_check())

    config_exists = DEFAULT_CONFIG_PATH.exists()
    checks.append(
        (
            "Config file",
            True,
            str(DEFAULT_CONFIG_PATH) if config_exists else "using defaults",
        )
    )
    checks.append(
        (
            "State directory",
            _writable(DEFAULT_STATE_DIR),
            str(DEFAULT_STATE_DIR),
        )
    )
    task_installed = install.is_task_installed()
    shortcut_installed = install.STARTUP_SHORTCUT.exists()
    if task_installed:
        autostart_detail = "task installed"
    elif shortcut_installed:
        autostart_detail = "startup shortcut installed"
    else:
        autostart_detail = "not installed (run `warpstream install`)"
    checks.append(
        (
            "Autostart",
            task_installed or shortcut_installed,
            autostart_detail,
        )
    )
    return checks


def _writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def print_checks(checks: list[tuple[str, bool, str]]) -> int:
    width = max(len(name) for name, _, _ in checks) + 2
    failed = 0
    for name, ok, detail in checks:
        marker = "PASS" if ok else "FAIL"
        if not ok:
            failed += 1
        print(f"[{marker}] {name:<{width}} {detail}")
    print()
    if failed:
        print(f"{failed} check(s) failed.")
        return 1
    print("All checks passed.")
    return 0
