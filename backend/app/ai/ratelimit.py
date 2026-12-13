"""Per-user sliding-window rate limiter for AI endpoints."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock


class PerUserRateLimiter:
    """In-memory sliding-window rate limiter keyed by user identifier."""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check_and_record(self, user_key: str) -> bool:
        """Return True if allowed and record request; False if limit exceeded."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._buckets[user_key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                return False
            bucket.append(now)
            return True
