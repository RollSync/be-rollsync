import time

import pytest

from app.core import ratelimit
from app.core.ratelimit import SlidingWindowLimiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    fake = FakeClock()
    monkeypatch.setattr(time, "monotonic", fake)
    return fake


def testAllowsUpToTheLimitThenSaysHowLongToWait(clock: FakeClock) -> None:
    limiter = SlidingWindowLimiter(limit=3, windowSeconds=60)
    assert [limiter.hit("ip").allowed for _ in range(3)] == [True, True, True]
    clock.now += 10
    refused = limiter.hit("ip")
    assert (refused.allowed, refused.retryAfterSeconds) == (False, 50)


def testKeysAreCountedApart(clock: FakeClock) -> None:
    limiter = SlidingWindowLimiter(limit=1, windowSeconds=60)
    assert limiter.hit("a").allowed and limiter.hit("b").allowed
    assert not limiter.hit("a").allowed


def testOldHitsLeaveTheWindow(clock: FakeClock) -> None:
    limiter = SlidingWindowLimiter(limit=2, windowSeconds=60)
    limiter.hit("ip")
    clock.now += 30
    limiter.hit("ip")
    clock.now += 31
    assert limiter.hit("ip").allowed
    assert not limiter.hit("ip").allowed


def testRefusedHitsDoNotExtendTheWait(clock: FakeClock) -> None:
    limiter = SlidingWindowLimiter(limit=1, windowSeconds=60)
    limiter.hit("ip")
    for _ in range(5):
        clock.now += 10
        limiter.hit("ip")
    clock.now += 11
    assert limiter.hit("ip").allowed


def testIdleKeysAreSweptAway(clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ratelimit, "SWEEP_EVERY_HITS", 3)
    limiter = SlidingWindowLimiter(limit=5, windowSeconds=60)
    limiter.hit("old")
    clock.now += 61
    limiter.hit("new")
    limiter.hit("new")
    assert set(limiter.hits) == {"new"}
