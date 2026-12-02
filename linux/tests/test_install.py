from __future__ import annotations

from pathlib import Path

import pytest

import warpstream.install as install_module


@pytest.fixture
def paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    systemd_dir = tmp_path / "systemd"
    autostart_dir = tmp_path / "autostart"
    monkeypatch.setattr(install_module, "SYSTEMD_DIR", systemd_dir)
    monkeypatch.setattr(install_module, "SYSTEMD_FILE", systemd_dir / "warpstream.service")
    monkeypatch.setattr(
        install_module,
        "SYSTEMD_WANTS_LINK",
        systemd_dir / "graphical-session.target.wants" / "warpstream.service",
    )
    monkeypatch.setattr(install_module, "AUTOSTART_DIR", autostart_dir)
    monkeypatch.setattr(
        install_module, "AUTOSTART_FILE", autostart_dir / "warpstream.desktop"
    )
    return tmp_path


def test_quote_exec_arg_handles_spaces_and_percent() -> None:
    assert install_module._quote_exec_arg("/usr/bin/python3") == "/usr/bin/python3"
    assert (
        install_module._quote_exec_arg("/opt/My App/python")
        == '"/opt/My App/python"'
    )
    assert (
        install_module._quote_exec_arg("/opt/100%/python")
        == '"/opt/100%%/python"'
    )


def test_install_defaults_to_systemd(
    monkeypatch: pytest.MonkeyPatch, paths: Path
) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(install_module, "_systemctl", lambda: "/usr/bin/systemctl")
    monkeypatch.setattr(
        install_module, "_run_systemctl", lambda *args: calls.append(args) or 0
    )

    method = install_module.install()

    assert method == "systemd"
    assert install_module.SYSTEMD_FILE.exists()
    assert not install_module.AUTOSTART_FILE.exists()
    assert ("daemon-reload",) in calls
    assert ("enable", install_module.SERVICE_NAME) in calls
    assert ("restart", install_module.SERVICE_NAME) in calls

    unit = install_module.SYSTEMD_FILE.read_text(encoding="utf-8")
    assert "ExecStart=" in unit
    assert "Restart=on-failure" in unit
    assert "WantedBy=graphical-session.target" in unit


def test_install_falls_back_to_autostart_without_systemctl(
    monkeypatch: pytest.MonkeyPatch, paths: Path
) -> None:
    monkeypatch.setattr(install_module, "_systemctl", lambda: None)

    method = install_module.install()

    assert method == "autostart"
    assert install_module.AUTOSTART_FILE.exists()
    assert not install_module.SYSTEMD_FILE.exists()


def test_install_autostart_removes_an_existing_service(
    monkeypatch: pytest.MonkeyPatch, paths: Path
) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(install_module, "_systemctl", lambda: "/usr/bin/systemctl")
    monkeypatch.setattr(
        install_module, "_run_systemctl", lambda *args: calls.append(args) or 0
    )
    install_module.SYSTEMD_FILE.parent.mkdir(parents=True, exist_ok=True)
    install_module.SYSTEMD_FILE.write_text("old unit", encoding="utf-8")

    install_module.install("autostart")

    assert ("disable", "--now", install_module.SERVICE_NAME) in calls
    assert not install_module.SYSTEMD_FILE.exists()
    assert install_module.AUTOSTART_FILE.exists()


def test_uninstall_stops_and_disables_the_service(
    monkeypatch: pytest.MonkeyPatch, paths: Path
) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(install_module, "_systemctl", lambda: "/usr/bin/systemctl")
    monkeypatch.setattr(
        install_module, "_run_systemctl", lambda *args: calls.append(args) or 0
    )
    install_module.SYSTEMD_FILE.parent.mkdir(parents=True, exist_ok=True)
    install_module.SYSTEMD_FILE.write_text("unit", encoding="utf-8")
    install_module.SYSTEMD_WANTS_LINK.parent.mkdir(parents=True, exist_ok=True)
    install_module.SYSTEMD_WANTS_LINK.symlink_to(install_module.SYSTEMD_FILE)

    install_module.uninstall()

    assert ("disable", "--now", install_module.SERVICE_NAME) in calls
    assert ("reset-failed", install_module.SERVICE_NAME) in calls
    assert ("daemon-reload",) in calls
    assert not install_module.SYSTEMD_FILE.exists()
    assert not install_module.SYSTEMD_WANTS_LINK.is_symlink()


def test_uninstall_removes_autostart_and_purges_data(
    monkeypatch: pytest.MonkeyPatch, paths: Path
) -> None:
    config_dir = paths / "config"
    state_dir = paths / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "config.toml").write_text("x", encoding="utf-8")
    (state_dir / "warpstream.log").write_text("x", encoding="utf-8")
    monkeypatch.setattr(install_module, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(install_module, "STATE_DIR", state_dir)
    monkeypatch.setattr(install_module, "_systemctl", lambda: None)
    install_module.AUTOSTART_FILE.parent.mkdir(parents=True, exist_ok=True)
    install_module.AUTOSTART_FILE.write_text("entry", encoding="utf-8")

    install_module.uninstall(purge=True)

    assert not install_module.AUTOSTART_FILE.exists()
    assert not config_dir.exists()
    assert not state_dir.exists()
