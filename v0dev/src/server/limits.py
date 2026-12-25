"""Limits that keep one visitor, or a burst of them, from blocking everyone else."""
import threading
import time
from collections import defaultdict
from contextlib import contextmanager

from src.server.errors import JobError


class RateLimit:
    """Allows `burst` requests at once, refilled evenly over a minute."""

    def __init__(self, per_minute: int, burst: int):
        self.rate, self.burst = per_minute / 60, burst
        self._left: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, who: str) -> bool:
        now = time.monotonic()
        with self._lock:
            if len(self._left) > 10_000:  # Forget visitors whose allowance is full again.
                self._left = {k: v for k, v in self._left.items() if v[0] + (now - v[1]) * self.rate < self.burst}
            left, seen = self._left.get(who, (self.burst, now))
            left = min(self.burst, left + (now - seen) * self.rate)
            self._left[who] = (left - 1 if left >= 1 else left, now)
            return left >= 1


class Slots:
    """A fixed number of places, with fewer for any one visitor. Never waits: full means try later."""

    def __init__(self, total: int, each: int, message: str):
        self.total, self.each, self.message = total, each, message
        self._used: dict[str, int] = defaultdict(int)
        self._lock = threading.Lock()

    @contextmanager
    def hold(self, who: str):
        with self._lock:
            if sum(self._used.values()) >= self.total or self._used.get(who, 0) >= self.each:
                raise JobError(self.message, 503)
            self._used[who] += 1
        try:
            yield
        finally:
            with self._lock:
                self._used[who] -= 1
                if not self._used[who]:
                    del self._used[who]
