"""A ceiling on expensive AI work within one indexing run.

Extraction enqueued a vision-model call for every embedded image it found, with
no cap anywhere: one PDF can carry thousands of images, and a folder multiplies
that by its file count. A single "index this folder" click could therefore
schedule effectively unlimited paid inference, which the existing retry/backoff
handles gracefully one call at a time and does nothing about in aggregate.

Counting rather than rate-limiting, and reset per run, because the risk is the
size of one run -- not a rate over time, and not a lifetime quota.

Thread-safe because extraction runs on several worker threads; without the lock
two workers could each read the same count and both admit the call that crosses
the limit.
"""
from __future__ import annotations

import threading


class RunBudget:
    """Grants a bounded number of expensive operations per run."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._used = 0
        self._lock = threading.Lock()

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def used(self) -> int:
        with self._lock:
            return self._used

    @property
    def exhausted(self) -> bool:
        with self._lock:
            return self._used >= self._limit

    def reset(self) -> None:
        """Start a new run. Called by the engine when a run begins."""
        with self._lock:
            self._used = 0

    def take(self, count: int = 1) -> int:
        """Claim up to ``count`` operations; returns how many were granted.

        Returns a partial grant rather than refusing outright so a document
        that straddles the limit still gets some of its images analysed
        instead of none -- the remainder is reported, not silently dropped.
        """
        if count <= 0:
            return 0
        with self._lock:
            granted = max(0, min(count, self._limit - self._used))
            self._used += granted
            return granted
