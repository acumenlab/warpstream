"""Window-manager backend selection."""

from __future__ import annotations

import asyncio
import logging
import time

from .base import BackendUnavailable, Window, WindowManager
from .gnome import GnomeBackend
from .noop import NoopBackend
from .x11 import X11Backend

log = logging.getLogger(__name__)

__all__ = [
    "BackendManager",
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
        try:
            await backend.connect()
        except Exception:
            await backend.shutdown()
            raise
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


class BackendManager:
    """Resolve a backend lazily and retry GNOME when it becomes available.

    The systemd user service can start before GNOME Shell has exported the Window
    Calls extension. Resolving ``auto`` once at startup would then pin the daemon to
    the X11 backend for the rest of the session. The manager keeps the current
    backend but re-attempts GNOME before each restart, which covers login races and
    extension reloads without blocking daemon startup.
    """

    def __init__(self, requested: str = "auto", bus=None) -> None:
        self.requested = requested
        self._bus = bus
        self._backend: WindowManager | None = None
        self._lock = asyncio.Lock()

    @property
    def backend(self) -> WindowManager | None:
        return self._backend

    @property
    def name(self) -> str:
        return self._backend.name if self._backend is not None else "none"

    async def get(self, *, gnome_wait_s: float = 0.0) -> WindowManager:
        """Return the best available backend, upgrading ``auto`` to GNOME if possible."""
        async with self._lock:
            if self._backend is None:
                self._backend = await create_backend(self.requested, self._bus)
            if self.requested == "auto" and self._backend.name != "gnome":
                await self._upgrade_to_gnome(gnome_wait_s)
            return self._backend

    async def refresh(self) -> WindowManager:
        """Force a new backend resolution, replacing the current instance."""
        async with self._lock:
            previous = self._backend
            backend = await create_backend(self.requested, self._bus)
            self._backend = backend
            if previous is not None and previous is not backend:
                await previous.shutdown()
            return backend

    async def shutdown(self) -> None:
        async with self._lock:
            if self._backend is not None:
                await self._backend.shutdown()
                self._backend = None

    async def _upgrade_to_gnome(self, wait_s: float) -> None:
        deadline = time.monotonic() + max(0.0, wait_s)
        while True:
            candidate = await self._new_gnome_backend()
            if candidate is not None:
                previous = self._backend
                self._backend = candidate
                log.info("Window backend upgraded to GNOME (Window Calls)")
                if previous is not None:
                    await previous.shutdown()
                return
            if time.monotonic() >= deadline:
                return
            await asyncio.sleep(0.2)

    async def _new_gnome_backend(self) -> WindowManager | None:
        try:
            return await create_backend("gnome", self._bus)
        except BackendUnavailable as exc:
            log.debug("GNOME backend still unavailable: %s", exc)
            return None
