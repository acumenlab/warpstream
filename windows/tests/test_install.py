from __future__ import annotations

import types

from warpstream import install as install_mod
from warpstream.install import task_xml


def test_task_xml_has_autostart_and_restart() -> None:
    xml = task_xml()
    assert "WarpStream" in xml
    assert "-m warpstream run" in xml
    assert "InteractiveToken" in xml
    assert "LeastPrivilege" in xml
    assert "<RestartOnFailure>" in xml
    assert "<Hidden>true</Hidden>" in xml
    assert "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>" in xml


def test_uninstall_purge_removes_state_and_config(tmp_path, monkeypatch) -> None:
    state_dir = tmp_path / "local" / "warpstream"
    config_dir = tmp_path / "roaming" / "warpstream"
    state_dir.mkdir(parents=True)
    config_dir.mkdir(parents=True)
    (state_dir / "warpstream.log").write_text("log", encoding="utf-8")
    (config_dir / "config.toml").write_text("config", encoding="utf-8")

    monkeypatch.setattr(install_mod, "DEFAULT_STATE_DIR", state_dir)
    monkeypatch.setattr(install_mod, "TASK_XML_PATH", state_dir / "warpstream-task.xml")
    monkeypatch.setattr(
        install_mod, "DEFAULT_CONFIG_PATH", config_dir / "config.toml"
    )
    monkeypatch.setattr(install_mod, "STARTUP_SHORTCUT", tmp_path / "WarpStream.lnk")
    monkeypatch.setattr(install_mod, "_stop_daemon", lambda: None)
    monkeypatch.setattr(
        install_mod,
        "_schtasks",
        lambda *args: types.SimpleNamespace(returncode=0, stdout="", stderr=""),
    )

    install_mod.uninstall(purge=True)

    assert not state_dir.exists()
    assert not config_dir.exists()
