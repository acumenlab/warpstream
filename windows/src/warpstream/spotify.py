"""Spotify process discovery and lifecycle helpers for Windows."""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import psutil

from . import windows_api

log = logging.getLogger(__name__)

SPOTIFY_NAMES = {"spotify.exe", "spotify"}
SPOTIFY_STORE_FAMILY = "SpotifyAB.SpotifyMusic_zpdnekdrzrea0"


@dataclass(frozen=True)
class SpotifyProcess:
    pid: int
    name: str
    exe: str
    cmdline: tuple[str, ...]


def find_processes() -> list[SpotifyProcess]:
    found: list[SpotifyProcess] = []
    for proc in psutil.process_iter(["pid", "name", "exe"]):
        try:
            info = proc.info
            name = (info.get("name") or "").lower()
            exe = info.get("exe") or ""
            if name not in SPOTIFY_NAMES and "spotify" not in exe.lower():
                continue
            try:
                cmdline = tuple(proc.cmdline())
            except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                cmdline = ()
            joined = " ".join(cmdline).lower()
            if "warpstream" in joined:
                continue
            found.append(
                SpotifyProcess(pid=int(proc.pid), name=name, exe=exe, cmdline=cmdline)
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return found


def _is_launcher(process: SpotifyProcess) -> bool:
    return process.name == "spotifylauncher.exe" or "spotifylauncher" in process.exe.lower()


def _app_processes() -> list[SpotifyProcess]:
    """Spotify processes that can own the real app window, excluding the Store launcher."""
    return [process for process in find_processes() if not _is_launcher(process)]


def find_main_pid() -> int | None:
    processes = _app_processes()
    if not processes:
        return None

    # Prefer a process that owns a real top-level window.
    windows = windows_api.find_windows_for_pids([process.pid for process in processes])
    main_window = windows_api.choose_main_window(windows)
    if main_window is not None:
        return main_window.pid

    # Otherwise pick a main process, not a Chromium helper.
    candidates = [
        process
        for process in processes
        if not any(arg.lower().startswith("--type=") for arg in process.cmdline)
    ]
    if candidates:
        return min(process.pid for process in candidates)
    return min(process.pid for process in processes)


def find_windows():
    processes = _app_processes()
    return windows_api.find_windows_for_pids([process.pid for process in processes])


def main_window():
    return windows_api.choose_main_window(find_windows())


def is_running() -> bool:
    return find_main_pid() is not None


def _process_tree(pid: int) -> list[psutil.Process]:
    try:
        root = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return []
    tree = [root]
    with contextlib.suppress(psutil.NoSuchProcess, psutil.AccessDenied):
        tree.extend(root.children(recursive=True))
    unique: dict[int, psutil.Process] = {}
    for process in tree:
        unique[process.pid] = process
    return list(unique.values())


def quit_spotify(timeout: float = 4.0) -> bool:
    """Close Spotify gracefully, then terminate its process tree if needed."""
    roots = find_processes()
    if not roots:
        log.info("Spotify is not running")
        return True

    tree: list[psutil.Process] = []
    for root in roots:
        tree.extend(_process_tree(root.pid))
    unique: dict[int, psutil.Process] = {process.pid: process for process in tree}
    tree = list(unique.values())
    pids = set(unique) or {process.pid for process in roots}
    log.info("Asking Spotify to quit (%s process(es))", len(pids))

    for window in windows_api.find_windows_for_pids(pids):
        windows_api.close_window(window.hwnd)

    if _wait_for_exit(pids, max(0.5, timeout / 2)):
        return True

    log.warning("Spotify did not close gracefully; terminating its process tree")
    for process in reversed(tree):
        with contextlib.suppress(psutil.NoSuchProcess, psutil.AccessDenied):
            process.terminate()
    if _wait_for_exit(pids, max(0.5, timeout / 2)):
        return True

    log.warning("Spotify ignored terminate; killing its process tree")
    for process in reversed(tree):
        with contextlib.suppress(psutil.NoSuchProcess, psutil.AccessDenied):
            process.kill()
    return _wait_for_exit(pids, 2.0)


def _wait_for_exit(pids: set[int], timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not any(psutil.pid_exists(pid) for pid in pids):
            return True
        time.sleep(0.05)
    return not any(psutil.pid_exists(pid) for pid in pids)


def resolve_executable(configured: str = "") -> Path | None:
    """Resolve classic, Microsoft Store, or a running Spotify executable."""
    if configured:
        candidate = Path(os.path.expandvars(configured)).expanduser()
        if candidate.exists():
            return candidate
        log.warning("Configured Spotify executable does not exist: %s", candidate)

    pid = find_main_pid()
    if pid is not None:
        try:
            running_exe = psutil.Process(pid).exe()
            if running_exe and Path(running_exe).exists():
                return Path(running_exe)
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            pass

    candidates = [
        Path(os.environ.get("APPDATA", "")) / "Spotify" / "Spotify.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WindowsApps" / "Spotify.exe",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate

    registry_path = _registry_executable()
    if registry_path is not None:
        return registry_path

    which = shutil.which("spotify")
    return Path(which) if which else None


def _registry_executable() -> Path | None:
    try:
        import winreg
    except ImportError:  # pragma: no cover - non-Windows
        return None

    roots = [winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE]
    subkey = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    for root in roots:
        try:
            with winreg.OpenKey(root, subkey) as uninstall:
                for index in range(winreg.QueryInfoKey(uninstall)[0]):
                    try:
                        name = winreg.EnumKey(uninstall, index)
                        with winreg.OpenKey(uninstall, name) as app:
                            display = str(winreg.QueryValueEx(app, "DisplayName")[0])
                            if "spotify" not in display.lower():
                                continue
                            for value_name in ("InstallLocation", "DisplayIcon"):
                                try:
                                    value = str(winreg.QueryValueEx(app, value_name)[0])
                                except OSError:
                                    continue
                                raw = value.split(",", 1)[0].strip('"')
                                path = Path(raw)
                                if path.is_dir():
                                    path = path / "Spotify.exe"
                                if path.exists():
                                    return path
                    except OSError:
                        continue
        except OSError:
            continue
    return None


def store_aumid(executable: Path) -> str | None:
    """Return the Application User Model ID for a Microsoft Store Spotify install."""
    path = executable.resolve()
    for parent in path.parents:
        if parent.parent.name.lower() != "windowsapps":
            continue
        # Package directories look like Name_Version_Arch__PublisherId.
        parts = parent.name.split("_")
        if len(parts) < 4:
            continue
        family = f"{parts[0]}_{parts[-1]}"
        return f"{family}!Spotify"
    if "windowsapps" in str(path).lower():
        # App Execution Alias path, e.g. %LOCALAPPDATA%\Microsoft\WindowsApps\Spotify.exe.
        return f"{SPOTIFY_STORE_FAMILY}!Spotify"
    return None


def is_store_app(executable: Path) -> bool:
    return "windowsapps" in str(executable).lower()


def _store_execution_alias(executable: Path) -> Path | None:
    """Return the App Execution Alias for a Store install, when it is usable.

    The alias can be started directly with command-line flags, unlike shell
    AUMID activation. Running the protected package executable directly is
    denied, so only the per-user WindowsApps alias is returned.
    """
    if executable.name.lower() != "spotify.exe":
        return None
    alias = (
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Microsoft"
        / "WindowsApps"
        / "Spotify.exe"
    )
    try:
        return alias if alias.exists() else None
    except OSError:
        return None


def _popen_minimized(executable: Path) -> subprocess.Popen:
    startupinfo = None
    if hasattr(subprocess, "STARTUPINFO"):
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 7  # SW_SHOWMINNOACTIVE
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    flags |= getattr(subprocess, "DETACHED_PROCESS", 0)
    return subprocess.Popen(  # noqa: S603 - path comes from config/detection
        [str(executable), "--minimized"],
        cwd=str(executable.parent),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        startupinfo=startupinfo,
        creationflags=flags,
    )


def launch_spotify(executable: Path | None) -> subprocess.Popen | None:
    if executable is None:
        log.error("Could not resolve a Spotify executable")
        return None

    if is_store_app(executable):
        alias = _store_execution_alias(executable)
        if alias is not None:
            # Start through the App Execution Alias with --minimized so the new
            # window does not appear on the user's current virtual desktop or
            # steal focus while the daemon moves it back.
            log.info("Launching Microsoft Store Spotify minimized: %s", alias)
            try:
                return _popen_minimized(alias)
            except OSError as exc:
                log.error("Could not launch Store Spotify: %s", exc)
                return None
        aumid = store_aumid(executable)
        if aumid is not None:
            # Fallback when the per-user execution alias is unavailable: Store
            # apps must be activated through the shell.
            log.info("Activating Microsoft Store Spotify: %s", aumid)
            try:
                return subprocess.Popen(  # noqa: S603 - AUMID derived from the package path
                    ["explorer.exe", f"shell:AppsFolder\\{aumid}"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError as exc:
                log.error("Could not activate Store Spotify: %s", exc)
                return None
        log.warning("Could not derive a Store AUMID; falling back to the executable")

    log.info("Launching Spotify minimized: %s", executable)
    try:
        return _popen_minimized(executable)
    except OSError as exc:
        log.error("Could not launch Spotify: %s", exc)
        return None
