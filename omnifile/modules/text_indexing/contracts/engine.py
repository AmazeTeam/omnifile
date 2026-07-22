"""
Public port for the text indexing engine.

Purpose:
    The stable contract the application layer (apps/worker, apps/api) depends on
    to drive indexing. Apps use this to *start / stop / observe* a run; they never
    construct or connect the pipeline stages themselves -- that wiring lives inside
    the text_indexing module (see application/factory.py).

Where it fits:
    Retrieval has its own port for querying; this port owns the indexing side.
    Concrete implementation: application/engine.py (TextIndexingEngine).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path


class ITextIndexingEngine(ABC):
    """Lifecycle contract for a text indexing run.

    Concurrency model: ``start`` launches discovery and the stage workers on
    real threads and returns immediately (non-blocking). Callers observe progress
    via ``status`` and shut down via ``stop``; ``wait`` optionally blocks until the
    current run has drained.
    """

    @abstractmethod
    def start(self, path: Path, recursive: bool = True) -> None:
        """Begin indexing ``path``. Non-blocking: returns once threads are running."""

    @abstractmethod
    def wait(self, poll_interval: float = 0.1) -> None:
        """Block until discovery has finished and every job reached a terminal state."""

    @abstractmethod
    def stop(self) -> None:
        """Request a graceful shutdown: stop discovery + workers and join their threads."""

    @abstractmethod
    def status(self) -> dict:
        """Return a {job_status: count} snapshot of the run for monitoring."""
