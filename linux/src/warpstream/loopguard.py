"""Restart rate limiting.

A restart is cheap, but an infinite kill/relaunch loop is not. The guard answers one
question: may we restart for this ad right now?

Limits:

* ``max_per_break`` restarts inside ``break_window_s`` seconds, regardless of ad id.
* ``max_per_hour`` restarts in a rolling hour.
* ``cooldown_s`` only suppresses the *same* ad id, so a genuinely new ad in the same
  break can still be skipped.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

HOUR = 3600.0


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str = ""
    fallback: bool = False


class LoopGuard:
    def __init__(
        self,
        *,
        max_per_break: int = 3,
        max_per_hour: int = 20,
        cooldown_s: float = 15.0,
        break_window_s: float = 120.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_per_break = max_per_break
        self.max_per_hour = max_per_hour
        self.cooldown_s = cooldown_s
        self.break_window_s = break_window_s
        self._clock = clock
        self._restarts: deque[float] = deque()
        self._identity: str | None = None
        self._break_count = 0
        self._break_started = 0.0
        self._last_restart = 0.0

    def _prune(self, now: float) -> None:
        while self._restarts and now - self._restarts[0] > HOUR:
            self._restarts.popleft()

    def _refresh_break(self, now: float) -> None:
        if self._break_count and now - self._break_started > self.break_window_s:
            self._break_count = 0
            self._break_started = 0.0

    def check(self, identity: str) -> Decision:
        now = self._clock()
        self._prune(now)
        self._refresh_break(now)

        if identity == self._identity and now - self._last_restart < self.cooldown_s:
            return Decision(False, "cooldown after the previous restart")

        if self._break_count >= self.max_per_break:
            return Decision(
                False,
                f"reached max_per_break ({self.max_per_break})",
                fallback=True,
            )
        if len(self._restarts) >= self.max_per_hour:
            return Decision(
                False,
                f"reached max_per_hour ({self.max_per_hour})",
                fallback=True,
            )
        return Decision(True)

    def record(self, identity: str) -> None:
        now = self._clock()
        self._refresh_break(now)
        if self._break_count == 0:
            self._break_started = now
        self._break_count += 1
        self._last_restart = now
        self._restarts.append(now)
        self._identity = identity

    def reset_break(self) -> None:
        """Explicitly forget the current break (used by tests and manual resets)."""
        self._break_count = 0
        self._break_started = 0.0
        self._identity = None
