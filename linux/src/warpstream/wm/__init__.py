"""Window-manager backend selection."""

from __future__ import annotations

import logging

from .base import BackendUnavailable, Window, WindowManager
from .gnome import GnomeBackend
from .noop import NoopBackend
from .x11 import X11Backend

log = logging.getLogger(__name__)

__all__ = [
    "BackendUnavailable",
    "Window",
    "WindowManager",
    "create_backend",
]


async def create_backend(name: str = "auto", bus=None) -> WindowManager:
    """Create the requested backend, falling back gracefully in ``auto`` mode."""
    if name == "noop":
        return NoopBackend()
    if name == "gnome":
        backend = GnomeBackend(bus)
        await backend.connect()
        return backend
    if name == "x11":
        return X11Backend()
    if name != "auto":
        raise ValueError(f"Unknown window backend: {name}")

    backend = GnomeBackend(bus)
    try:
        await backend.connect()
        log.info("Using GNOME (Window Calls) window backend")
        return backend
    except BackendUnavailable as exc:
        log.info("GNOME backend unavailable: %s", exc)
        await backend.shutdown()

    try:
        x11_backend = X11Backend()
        log.info("Using X11 (wmctrl) window backend")
        return x11_backend
    except BackendUnavailable as exc:
        log.info("X11 backend unavailable: %s", exc)

    log.warning("No window backend available; focus/workspace restoration is disabled")
    return NoopBackend()
