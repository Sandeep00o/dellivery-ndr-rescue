from __future__ import annotations

import asyncio
import math
import time
from collections import deque
from collections.abc import Awaitable, Callable


class AsyncSlidingWindowRateLimiter:
    """Concurrency-safe sliding-window rate limiter with shared server cooldown.

    Designed to respect the documented TMS limit of 30 requests per 60 seconds
    per API key across concurrent coroutines within the process.
    """

    def __init__(
        self,
        max_requests: int = 30,
        window_seconds: float = 60.0,
        *,
        clock: Callable[[], float] | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        if max_requests < 1:
            raise ValueError("max_requests must be >= 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")

        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._clock = clock or time.monotonic
        self._sleep = sleep_fn or asyncio.sleep
        self._timestamps: deque[float] = deque()
        self._cooldown_until: float = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> float:
        """Wait until a request slot is available and record dispatch time.

        Returns the total seconds waited.
        """
        total_waited = 0.0
        while True:
            wait_for = 0.0
            async with self._lock:
                now = self._clock()

                if self._cooldown_until > now:
                    wait_for = self._cooldown_until - now
                else:
                    cutoff = now - self.window_seconds
                    while self._timestamps and self._timestamps[0] <= cutoff:
                        self._timestamps.popleft()

                    if len(self._timestamps) < self.max_requests:
                        self._timestamps.append(now)
                        return total_waited

                    oldest = self._timestamps[0]
                    wait_for = max(0.0, (oldest + self.window_seconds) - now)

            if wait_for > 0:
                await self._sleep(wait_for)
                total_waited += wait_for

    async def penalize(self, retry_after_seconds: float) -> None:
        """Pause all concurrent callers after receiving HTTP 429."""
        if not math.isfinite(retry_after_seconds) or retry_after_seconds <= 0:
            return
        async with self._lock:
            target = self._clock() + retry_after_seconds
            if target > self._cooldown_until:
                self._cooldown_until = target

    def current_window_count(self) -> int:
        """Return active timestamps within the current sliding window without mutating state."""
        cutoff = self._clock() - self.window_seconds
        return sum(1 for ts in self._timestamps if ts > cutoff)