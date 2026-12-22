"""Rate limiting: at most N requests per time window from the same key (an IP address).

Why on top of the account lockout? The lockout counts failures per ACCOUNT. Someone
trying a few passwords on many accounts, or locking other people out on purpose,
never hits it. A limit per IP slows that one attacker down, whatever names they try.

"Sliding window": for each key we keep the times of its recent requests. A new
request is allowed if fewer than `max_hits` happened in the last `window` seconds.

Kept in memory: simple and fast, but it resets on restart and isn't shared between
several server processes. Good enough for one server; a shared store can replace it later.
"""

import math
import time
from collections import deque
from collections.abc import Callable

from starlette.requests import Request

# Above this many tracked keys, old ones are swept out, so memory stays small
# even if requests come from a huge number of addresses.
_SWEEP_ABOVE = 10_000


class RateLimiter:
    """Allow at most `max_hits` requests per `window_seconds` for each key."""

    def __init__(
        self,
        max_hits: int,
        window_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """`clock` returns the current time in seconds. Tests pass a fake one to skip ahead.

        time.monotonic, not time.time: it never jumps back when the computer's
        clock is changed, so a window can't be cheated by changing the date.
        """
        self.max_hits = max_hits
        self.window_seconds = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str) -> bool:
        """Record one request for `key`. Return False if it is over the limit."""
        now = self._clock()
        if len(self._hits) > _SWEEP_ABOVE:
            self._sweep(now)
        hits = self._hits.setdefault(key, deque())
        self._forget_old(hits, now)
        if len(hits) >= self.max_hits:
            return False  # a refused request isn't recorded, so waiting is enough to get in
        hits.append(now)
        return True

    def retry_after(self, key: str) -> int:
        """Whole seconds until `key` may try again (0 if it may already).

        This is the Retry-After header of a 429 answer. A place opens when the OLDEST
        counted request leaves the window. Rounded up, so waiting this long is enough.
        """
        hits = self._hits.get(key)
        if not hits or len(hits) < self.max_hits:
            return 0
        return max(0, math.ceil(hits[0] + self.window_seconds - self._clock()))

    def _forget_old(self, hits: deque[float], now: float) -> None:
        """Drop the times that are outside the window. Oldest are on the left."""
        while hits and hits[0] <= now - self.window_seconds:
            hits.popleft()  # deque: removing from the left is fast (a list would shift everything)

    def _sweep(self, now: float) -> None:
        """Remove every key with no request inside the window."""
        for key in list(self._hits):  # list(): we delete while looping
            self._forget_old(self._hits[key], now)
            if not self._hits[key]:
                del self._hits[key]


def client_ip(request: Request) -> str:
    """The visitor's IP address, the usual key for rate limiting.

    ⚠️ Behind a proxy (on the hosting service) this is the proxy's address. The deploy
    step (F13) must run uvicorn with --proxy-headers so the real address is used.
    """
    return request.client.host if request.client else "unknown"
