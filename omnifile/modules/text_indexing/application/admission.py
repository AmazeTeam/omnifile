"""
Admission control for indexing work.

Purpose:
    Own the single decision "may a worker claim its next unit of work right
    now?". Today that decision is binary and global -- running or paused -- but
    isolating it here is the point: it is the one seam a real job
    scheduler/queue needs, and every worker already asks through it.

Why this shape (and not a flag on the engine):
    Pause is *admission control*, not shutdown. A future scheduler that wants
    priorities, per-source ordering, concurrency caps or time windows replaces
    the body of ``may_admit`` with policy -- the orchestrator, the stage
    workers and the discovery producer never change, because they already ask
    before claiming rather than assuming they may. Putting a boolean on the
    engine instead would leave every caller reading engine state directly, and
    that is exactly the coupling that makes scheduling a rewrite later.

Drain-safe by construction:
    The gate is consulted *before* claiming, never during. A worker that has
    already claimed a job always finishes its ``run_once()``, so pausing can
    never abandon a job mid-stage, tear a write, or leave a row in a '*-ing'
    state needing recovery. Pause therefore stops the pipeline taking on new
    work; it does not interrupt work in flight.

Called by:
    - WorkerOrchestrator (before each ``run_once``)
    - DiscoveryProducer (before enqueuing each discovered file)
    - TextIndexingEngine (exposes pause/resume/is_paused)
"""
from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)


class AdmissionGate:
    """
    Responsibility:
        Answer "may work be admitted now?" and let a caller block cheaply
        until the answer becomes yes.

    Collaborators:
        None. Deliberately dependency-free so the scheduling policy that
        eventually lives here has nothing infrastructural to unpick.

    Expected lifecycle:
        One per engine, created open. ``pause``/``resume`` are idempotent and
        safe to call from any thread, including while a run is active or while
        no run exists at all.
    """

    def __init__(self) -> None:
        # Event *set* == open, so waiters block naturally while paused and are
        # released together the moment resume() sets it.
        self._open = threading.Event()
        self._open.set()

    def may_admit(self) -> bool:
        """True when a worker may claim its next unit of work."""
        return self._open.is_set()

    @property
    def is_paused(self) -> bool:
        return not self._open.is_set()

    def pause(self) -> None:
        """Stop admitting new work. Work already in flight still completes."""
        if self._open.is_set():
            self._open.clear()
            logger.info("Indexing paused: no new work will be claimed.")

    def resume(self) -> None:
        """Start admitting work again."""
        if not self._open.is_set():
            self._open.set()
            logger.info("Indexing resumed.")

    def wait_until_open(self, timeout: float) -> bool:
        """Block up to ``timeout`` seconds for the gate to open.

        Returns True if it is open on return. Lets a paused worker thread idle
        without spinning, while still waking promptly on resume -- and, because
        it is bounded, without ignoring a stop signal checked by its caller.
        """
        return self._open.wait(timeout)
