from __future__ import annotations

from typing import Any

import pytest

import warpstream.wm as wm_module
from warpstream.wm import BackendManager, BackendUnavailable


class StubBackend:
    def __init__(self, name: str) -> None:
        self.name = name
        self.shutdown_calls = 0

    async def shutdown(self) -> None:
        self.shutdown_calls += 1


def _fake_backend_factory(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {"gnome": False, "requests": []}

    async def fake_create(name: str = "auto", bus=None):
        state["requests"].append(name)
        if name == "auto":
            return await fake_create("gnome" if state["gnome"] else "x11", bus)
        if name == "gnome":
            if not state["gnome"]:
                raise BackendUnavailable("Window Calls is not ready")
            return StubBackend("gnome")
        if name in {"x11", "noop"}:
            return StubBackend(name)
        raise AssertionError(f"unexpected backend request: {name}")

    monkeypatch.setattr(wm_module, "create_backend", fake_create)
    return state


async def test_auto_falls_back_then_upgrades_when_gnome_appears(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _fake_backend_factory(monkeypatch)
    manager = BackendManager("auto")

    first = await manager.get()
    assert first.name == "x11"
    assert manager.name == "x11"

    state["gnome"] = True
    upgraded = await manager.get()

    assert upgraded.name == "gnome"
    assert manager.name == "gnome"
    assert first.shutdown_calls == 1


async def test_explicit_x11_never_attempts_gnome(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _fake_backend_factory(monkeypatch)
    manager = BackendManager("x11")

    backend = await manager.get()
    await manager.get()

    assert backend.name == "x11"
    assert state["requests"] == ["x11"]


async def test_refresh_re_resolves_auto_and_replaces_the_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _fake_backend_factory(monkeypatch)
    manager = BackendManager("auto")
    first = await manager.get()
    assert first.name == "x11"

    state["gnome"] = True
    backend = await manager.refresh()

    assert backend.name == "gnome"
    assert first.shutdown_calls == 1


async def test_shutdown_closes_the_current_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_backend_factory(monkeypatch)
    manager = BackendManager("x11")
    backend = await manager.get()

    await manager.shutdown()

    assert backend.shutdown_calls == 1
    assert manager.backend is None
