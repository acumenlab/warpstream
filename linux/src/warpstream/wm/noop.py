"""No-op window backend.

Used when no supported window manager is available. Ads are still skipped; focus and
workspace restoration are simply skipped.
"""

from __future__ import annotations

import logging

from .base import Window

log = logging.getLogger(__name__)


class NoopBackend:
    name = "noop"

    async def list_windows(self) -> list[Window]:
        return []

    async def details(self, window_id: int) -> Window | None:
        return None

    async def activate(self, window_id: int) -> None:
        log.debug("noop: activate(%s)", window_id)

    async def move_to_workspace(self, window_id: int, workspace: int) -> None:
        log.debug("noop: move_to_workspace(%s, %s)", window_id, workspace)

    async def set_sticky(self, window_id: int, sticky: bool) -> None:
        log.debug("noop: set_sticky(%s, %s)", window_id, sticky)

    async def minimize(self, window_id: int) -> None:
        log.debug("noop: minimize(%s)", window_id)

    async def unminimize(self, window_id: int) -> None:
        log.debug("noop: unminimize(%s)", window_id)

    async def maximize(self, window_id: int) -> None:
        log.debug("noop: maximize(%s)", window_id)

    async def unmaximize(self, window_id: int) -> None:
        log.debug("noop: unmaximize(%s)", window_id)

    async def shutdown(self) -> None:
        return None
