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

    def pause(self) -> None:
        """Stop admitting new work; let everything in flight finish.

        Distinct from ``stop``: threads stay alive and no job state changes, so
        resuming is free and needs no recovery pass. This is admission control
        -- the seam a real scheduler (priorities, ordering, windows) would take
        over -- which is why it is a lifecycle operation of this port rather
        than a flag callers read off the engine.

        Concrete no-op default so an engine that cannot pause is still a valid
        implementation of this port; the real one overrides it.
        """
        return None

    def resume(self) -> None:
        """Resume admitting work. Idempotent; see ``pause``."""
        return None

    def update_vision_client(self, vision_client) -> None:
        """Swap the VLM client an already-running engine uses, live.

        Lets a Settings VLM change reach an in-progress or already-started
        indexing run instead of only the next backend start. Concrete no-op
        default so an engine that cannot live-swap collaborators is still a
        valid implementation of this port; the real one overrides it.
        """
        return None

    def update_embedder(self, embedder) -> None:
        """Swap the embedder an already-running engine uses, live. See
        ``update_vision_client``; same no-op-default reasoning."""
        return None

    @abstractmethod
    def status(self) -> dict:
        """Return a {job_status: count} snapshot of the run for monitoring.

        Includes ``paused`` (bool) alongside the counts, ``enqueued``,
        ``discovery_done`` and ``active`` keys.
        """
