"""Rate limiting: token bucket (input flood control) and exponential login back-off."""
from __future__ import annotations

import collections
import time
from typing import Callable


class TokenBucket:
    def __init__(self, rate: float, burst: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.rate, self.burst, self._clock = rate, burst, clock
        self._tokens, self._t = burst, clock()

    def allow(self, n: float = 1.0) -> bool:
        now = self._clock()
        self._tokens = min(self.burst, self._tokens + (now - self._t) * self.rate)
        self._t = now
        if self._tokens >= n:
            self._tokens -= n
            return True
        return False


class LoginLimiter:
    """After `threshold` failures inside `window` seconds, each further failure doubles the wait (max `max_delay`)."""

    def __init__(self, threshold: int = 4, window: float = 900.0, max_delay: float = 900.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.threshold, self.window, self.max_delay, self._clock = threshold, window, max_delay, clock
        self._fails: dict[str, collections.deque[float]] = {}

    def _prune(self, key: str) -> collections.deque:
        q = self._fails.setdefault(key, collections.deque())
        now = self._clock()
        while q and now - q[0] > self.window:
            q.popleft()
        return q

    def check(self, key: str) -> float:
        q = self._prune(key)
        n = len(q)
        if n < self.threshold:
            return 0.0
        delay = min(self.max_delay, 2.0 ** (n - self.threshold + 1))
        return max(0.0, q[-1] + delay - self._clock())

    def fail(self, key: str) -> None:
        self._prune(key).append(self._clock())
        if len(self._fails) > 2000:  # bound memory
            for k in [k for k, v in self._fails.items() if not v][:1000]:
                self._fails.pop(k, None)

    def success(self, key: str) -> None:
        self._fails.pop(key, None)
