"""Thread-safe round-robin rotation over a fixed list of items.

Shared by every Groq-backed client (LLM generation, VLM image analysis) to
spread calls across several API keys instead of hammering one -- worker
threads call a client concurrently, so picking "the next key" must be
atomic: two threads reading the same index before either advances it would
send both requests through the same key instead of splitting the load.
"""
from __future__ import annotations

import itertools
import threading
from typing import Generic, TypeVar

T = TypeVar("T")


class KeyRotator(Generic[T]):
    """Cycles through ``items`` one at a time, safely across threads."""

    def __init__(self, items: list[T]) -> None:
        if not items:
            raise ValueError("KeyRotator requires at least one item.")
        self._items = list(items)
        self._counter = itertools.count()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._items)

    def next(self) -> T:
        # The lock makes "read the counter, pick the item" one atomic step;
        # itertools.count().__next__ alone is safe per-call but two threads
        # could still both land on the same index between reading it and
        # indexing -- the lock removes that window.
        with self._lock:
            i = next(self._counter)
        return self._items[i % len(self._items)]
