from __future__ import annotations

from warpstream.loopguard import LoopGuard


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_allows_and_records() -> None:
    guard = LoopGuard(max_per_break=1, max_per_hour=2, cooldown_s=10, clock=Clock())
    assert guard.check("a").allowed
    guard.record("a")
    blocked = guard.check("a")
    assert not blocked.allowed
    assert "cooldown" in blocked.reason


def test_break_limit_and_fallback() -> None:
    clock = Clock()
    guard = LoopGuard(max_per_break=1, max_per_hour=10, cooldown_s=0, clock=clock)
    assert guard.check("a").allowed
    guard.record("a")
    clock.now += 1
    decision = guard.check("b")
    assert not decision.allowed
    assert decision.fallback


def test_hour_limit() -> None:
    clock = Clock()
    guard = LoopGuard(max_per_break=10, max_per_hour=1, cooldown_s=0, clock=clock)
    assert guard.check("a").allowed
    guard.record("a")
    clock.now += 1
    decision = guard.check("b")
    assert not decision.allowed
    assert "max_per_hour" in decision.reason
