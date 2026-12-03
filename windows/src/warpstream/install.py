"""Install and uninstall the per-user Task Scheduler entry or startup shortcut."""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from .config import DEFAULT_CONFIG_PATH, DEFAULT_STATE_DIR

log = logging.getLogger(__name__)

TASK_NAME = "WarpStream"
STARTUP_DIR = (
    Path(os.environ.get("APPDATA", ""))
    / "Microsoft"
    / "Windows"
    / "Start Menu"
    / "Programs"
    / "Startup"
)
STARTUP_SHORTCUT = STARTUP_DIR / "WarpStream.lnk"
TASK_XML_PATH = DEFAULT_STATE_DIR / "warpstream-task.xml"
WINDOWS_DIR = Path(__file__).resolve().parents[2]


def _pythonw() -> Path:
    candidate = Path(sys.executable).with_name("pythonw.exe")
    return candidate if candidate.exists() else Path(sys.executable)


def _user_id() -> str:
    domain = os.environ.get("USERDOMAIN", "").strip()
    user = os.environ.get("USERNAME", "").strip()
    return f"{domain}\\{user}" if domain and user else user or "current-user"


def task_xml() -> str:
    command = escape(str(_pythonw()))
    working = escape(str(WINDOWS_DIR))
    user = escape(_user_id())
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>WarpStream</Author>
    <Description>WarpStream Spotify ad skipper</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{user}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>true</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <DisallowStartOnRemoteAppSession>false</DisallowStartOnRemoteAppSession>
    <UseUnifiedSchedulingEngine>true</UseUnifiedSchedulingEngine>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>3</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{command}</Command>
      <Arguments>-m warpstream run</Arguments>
      <WorkingDirectory>{working}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def _schtasks(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["schtasks", *args],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def is_task_installed() -> bool:
    try:
        return _schtasks("/Query", "/TN", TASK_NAME).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _install_task_scheduler() -> Path:
    DEFAULT_STATE_DIR.mkdir(parents=True, exist_ok=True)
    TASK_XML_PATH.write_text(task_xml(), encoding="utf-16")
    result = _schtasks("/Create", "/TN", TASK_NAME, "/XML", str(TASK_XML_PATH), "/F")
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"schtasks could not create {TASK_NAME}: {detail}")
    log.info("Installed Task Scheduler task %s", TASK_NAME)
    return TASK_XML_PATH


def start_task() -> bool:
    try:
        result = _schtasks("/Run", "/TN", TASK_NAME)
        if result.returncode != 0:
            log.warning("Could not start %s: %s", TASK_NAME, result.stderr.strip())
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Could not start %s: %s", TASK_NAME, exc)
        return False


def _install_startup_shortcut() -> Path:
    try:
        import pythoncom
        from win32com.client import Dispatch
    except ImportError as exc:  # pragma: no cover - pywin32 is a runtime dependency
        raise RuntimeError("pywin32 is required for the startup-folder method") from exc

    STARTUP_DIR.mkdir(parents=True, exist_ok=True)
    pythoncom.CoInitialize()
    try:
        shell = Dispatch("WScript.Shell")
        shortcut = shell.CreateShortCut(str(STARTUP_SHORTCUT))
        shortcut.Targetpath = str(_pythonw())
        shortcut.Arguments = "-m warpstream run"
        shortcut.WorkingDirectory = str(WINDOWS_DIR)
        shortcut.Description = "WarpStream Spotify ad skipper"
        shortcut.save()
    finally:
        pythoncom.CoUninitialize()
    log.info("Installed startup shortcut %s", STARTUP_SHORTCUT)
    return STARTUP_SHORTCUT


def install(method: str = "task", *, start: bool = True) -> str:
    if method == "startup-folder":
        _install_startup_shortcut()
        return "startup-folder"
    if method != "task":
        raise ValueError(f"Unknown install method: {method}")
    _install_task_scheduler()
    if start:
        start_task()
    return "task"


def uninstall(*, purge: bool = False) -> None:
    _stop_daemon()
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        _schtasks("/Delete", "/TN", TASK_NAME, "/F")
    if STARTUP_SHORTCUT.exists():
        STARTUP_SHORTCUT.unlink()
        log.info("Removed %s", STARTUP_SHORTCUT)
    if purge:
        for path in {DEFAULT_STATE_DIR, TASK_XML_PATH.parent, DEFAULT_CONFIG_PATH.parent}:
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)
                log.info("Removed %s", path)


def _stop_daemon() -> None:
    try:
        import psutil
    except ImportError:  # pragma: no cover
        return
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            cmdline = " ".join(proc.info.get("cmdline") or []).lower()
            if "-m warpstream run" in cmdline:
                proc.terminate()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
