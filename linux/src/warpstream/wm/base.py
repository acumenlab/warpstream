"""Window-manager backend abstraction."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class Window:
    id: int
    wm_class: str
    title: str
    pid: int
    workspace: int
    focused: bool = False
    minimized: bool = False
    maximized: bool = False
    sticky: bool = False

    @property
    def is_spotify(self) -> bool:
        return "spotify" in (self.wm_class or "").lower()


class BackendUnavailable(RuntimeError):
    """Raised when a backend cannot be used in this session."""


@runtime_checkable
class WindowManager(Protocol):
    name: str

    async def list_windows(self) -> list[Window]: ...

    async def details(self, window_id: int) -> Window | None: ...

    async def activate(self, window_id: int) -> None: ...

    async def move_to_workspace(self, window_id: int, workspace: int) -> None: ...

    async def set_sticky(self, window_id: int, sticky: bool) -> None: ...

    async def minimize(self, window_id: int) -> None: ...

    async def unminimize(self, window_id: int) -> None: ...

    async def maximize(self, window_id: int) -> None: ...

    async def unmaximize(self, window_id: int) -> None: ...

    async def shutdown(self) -> None: ...
