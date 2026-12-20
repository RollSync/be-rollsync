# A sliding-window limit kept in the API's memory (one API container, so this
# is exact enough; system design §11). The event loop runs one coroutine at a
# time and hit() never awaits, so two requests can't both slip through.

import math
import time
from collections import deque
from dataclasses import dataclass

# Keys idle for a whole window are dropped after this many hits, so the table
# doesn't grow with every IP ever seen.
SWEEP_EVERY_HITS = 1000


@dataclass(frozen=True)
class RateDecision:
    allowed: bool
    retryAfterSeconds: int


class SlidingWindowLimiter:
    def __init__(self, limit: int, windowSeconds: int) -> None:
        self.limit = limit
        self.windowSeconds = windowSeconds
        self.hits: dict[str, deque[float]] = {}
        self.hitsSinceSweep = 0

    # Count one attempt for the key, unless the key is already at its limit.
    def hit(self, key: str) -> RateDecision:
        now = time.monotonic()
        self.sweepIfDue(now)
        recent = self.recentHits(key, now)
        if len(recent) >= self.limit:
            return RateDecision(False, math.ceil(recent[0] + self.windowSeconds - now))
        recent.append(now)
        return RateDecision(True, 0)

    def sweepIfDue(self, now: float) -> None:
        self.hitsSinceSweep += 1
        if self.hitsSinceSweep < SWEEP_EVERY_HITS:
            return
        self.hitsSinceSweep = 0
        idle = [key for key, recent in self.hits.items() if recent[-1] <= now - self.windowSeconds]
        for key in idle:
            del self.hits[key]

    # The key's hits inside the window; older ones are dropped.
    def recentHits(self, key: str, now: float) -> deque[float]:
        recent = self.hits.setdefault(key, deque())
        while recent and recent[0] <= now - self.windowSeconds:
            recent.popleft()
        return recent
