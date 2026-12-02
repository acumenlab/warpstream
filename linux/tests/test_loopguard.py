from __future__ import annotations

from warpstream.loopguard import LoopGuard


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_allows_until_max_per_break() -> None:
    clock = Clock()
    guard = LoopGuard(max_per_break=2, max_per_hour=10, cooldown_s=0, clock=clock)

    assert guard.check("ad-1").allowed
    guard.record("ad-1")
    assert guard.check("ad-1").allowed
    guard.record("ad-1")

    decision = guard.check("ad-1")
    assert not decision.allowed
    assert decision.fallback
    assert "max_per_break" in decision.reason


def test_cooldown_blocks_the_same_ad_only() -> None:
    clock = Clock()
    guard = LoopGuard(cooldown_s=15, clock=clock)
    guard.record("ad-1")

    clock.advance(5)
    decision = guard.check("ad-1")
    assert not decision.allowed
    assert "cooldown" in decision.reason

    assert guard.check("ad-2").allowed

    clock.advance(11)
    assert guard.check("ad-1").allowed


def test_hourly_limit() -> None:
    clock = Clock()
    guard = LoopGuard(max_per_break=100, max_per_hour=2, cooldown_s=0, clock=clock)
    guard.record("a")
    guard.record("b")

    assert not guard.check("c").allowed

    clock.advance(3601)
    assert guard.check("c").allowed


def test_break_window_resets_count() -> None:
    clock = Clock()
    guard = LoopGuard(
        max_per_break=1,
        max_per_hour=10,
        cooldown_s=0,
        break_window_s=120,
        clock=clock,
    )
    guard.record("a")
    assert not guard.check("b").allowed

    clock.advance(121)
    assert guard.check("b").allowed


def test_reset_break() -> None:
    clock = Clock()
    guard = LoopGuard(max_per_break=1, max_per_hour=10, cooldown_s=0, clock=clock)
    guard.record("a")
    assert not guard.check("a").allowed

    guard.reset_break()
    assert guard.check("a").allowed
