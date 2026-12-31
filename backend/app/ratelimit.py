"""Tiny in-memory sliding-window limiter for the single-process deployment."""

from __future__ import annotations

import threading
import time
from collections import deque


class SlidingWindowLimiter:
    def __init__(self, max_keys: int = 10_000) -> None:
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._max_keys = max_keys

    def _prune(self, key: str, now: float, window_seconds: float) -> deque[float]:
        events = self._events.setdefault(key, deque())
        cutoff = now - window_seconds
        while events and events[0] <= cutoff:
            events.popleft()
        return events

    def allow(self, key: str, limit: int, window_seconds: float) -> bool:
        """Record an event if under the limit."""
        now = time.monotonic()
        with self._lock:
            if len(self._events) >= self._max_keys and key not in self._events:
                self._events.clear()
            events = self._prune(key, now, window_seconds)
            if len(events) >= limit:
                return False
            events.append(now)
            return True

    def too_many(self, key: str, limit: int, window_seconds: float) -> bool:
        """True when the window already contains at least `limit` events."""
        now = time.monotonic()
        with self._lock:
            return len(self._prune(key, now, window_seconds)) >= limit

    def record(self, key: str) -> None:
        with self._lock:
            self._events.setdefault(key, deque()).append(time.monotonic())

    def clear(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


limiter = SlidingWindowLimiter()
