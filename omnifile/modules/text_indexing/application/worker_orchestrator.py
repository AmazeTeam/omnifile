"""
Worker orchestrator (real, thread-based concurrency).

Purpose:
    Manage concurrent execution of the pipeline stage workers. Each stage runs on
    one or more dedicated OS threads (counts come from WorkerConfig), so extraction,
    embedding, and storage make progress simultaneously -- genuine concurrency, not
    a single-threaded round-robin over run_once().

Where it fits (docs/indexing/engine/worker_orchestrator.md):
    "Creating, managing, and shutting down workers", "Controlling concurrent
    execution of pipeline stages", "Tracking worker execution state and ensuring
    unused resources are released", "Handling worker failures."

Worker model:
    A stage worker exposes ``run_once() -> bool`` (True = did work, False = queue
    empty). The orchestrator wraps it in a thread loop: keep calling run_once();
    when it returns False, sleep for the poll interval (interruptibly) so an idle
    stage does not spin. Claiming is atomic in the Jobs Buffer (BEGIN IMMEDIATE),
    so multiple threads on the same stage never process the same job twice.

Called by:
    - text_indexing.application.engine.TextIndexingEngine.
"""
from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Protocol

from omnifile.modules.text_indexing.application.admission import AdmissionGate

if TYPE_CHECKING:
    from omnifile.config.worker import WorkerConfig

logger = logging.getLogger(__name__)


class _StageWorker(Protocol):
    """Structural type for anything the orchestrator can run: a run_once() loop."""

    def run_once(self) -> bool:  # pragma: no cover - structural typing only
        ...


class WorkerOrchestrator:
    """
    Responsibility:
        Own the worker threads for one indexing run. Spin up ``thread_count``
        threads per stage worker, run each in a poll loop, and join them all on
        shutdown.

    Collaborators:
        The stage workers (ExtractionWorker/EmbeddingWorker/StorageWorker) and
        WorkerConfig (poll cadence).

    Expected lifecycle:
        Created by the factory with the stage workers already wired. ``start()``
        launches the threads (non-blocking); ``stop()`` signals them to finish the
        current run_once() and joins. Reusable across runs (start after a stop).
    """

    def __init__(
        self,
        stages: "list[tuple[_StageWorker, int]]",
        config: "WorkerConfig",
        gate: "AdmissionGate | None" = None,
    ) -> None:
        """
        Inputs:
            stages: (worker, thread_count) pairs -- how many threads to devote to
                    each stage worker.
            config: supplies poll_interval_seconds (idle back-off).
            gate: admission control -- consulted before each claim. Defaults to
                  a permanently-open gate so callers that never pause (tests,
                  the CLI worker) need not supply one.
        """
        self._stages = [(worker, max(1, int(count))) for worker, count in stages]
        self._config = config
        self._gate = gate or AdmissionGate()
        self._stop_event = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        """Launch all worker threads. Non-blocking; returns once threads are running."""
        if self._threads:
            raise RuntimeError("WorkerOrchestrator already started; call stop() first.")

        self._stop_event.clear()
        for worker, count in self._stages:
            stage_name = type(worker).__name__
            for i in range(count):
                thread = threading.Thread(
                    target=self._run_loop,
                    args=(worker,),
                    name=f"{stage_name}-{i}",
                    daemon=True,
                )
                thread.start()
                self._threads.append(thread)

        logger.info(
            "WorkerOrchestrator started: %d threads across %d stage(s).",
            len(self._threads),
            len(self._stages),
        )

    def _run_loop(self, worker: "_StageWorker") -> None:
        """Poll one worker until stop: run_once() while there is work, else sleep."""
        poll = self._config.poll_interval_seconds
        while not self._stop_event.is_set():
            # Admission is checked BEFORE claiming, never during: a run_once()
            # already underway always finishes, so pausing never abandons a job
            # mid-stage or leaves a row in a '*-ing' state needing recovery.
            # Bounded wait rather than an indefinite one so stop() still takes
            # effect promptly while paused.
            if not self._gate.may_admit():
                self._gate.wait_until_open(poll)
                continue
            try:
                did_work = worker.run_once()
            except Exception:  # noqa: BLE001 - a worker loop must never die silently
                logger.exception(
                    "Worker %s crashed in run_once(); backing off.",
                    type(worker).__name__,
                )
                did_work = False
            if not did_work:
                # No claimable job right now (queue empty or upstream still busy);
                # wait interruptibly so stop() takes effect immediately.
                self._stop_event.wait(poll)

    def find_stage(self, worker_type: type) -> "_StageWorker | None":
        """Return the stage worker instance of ``worker_type``, if one was
        wired in -- e.g. the single shared ``ImageWorker`` every thread of
        that stage polls. Lets a caller reach an already-running worker to
        swap a collaborator live (see ``TextIndexingEngine.update_vision_client``/
        ``update_embedder``) without tearing down and rebuilding the whole
        engine (buffers, gate, other stages' threads)."""
        for worker, _count in self._stages:
            if isinstance(worker, worker_type):
                return worker
        return None

    def stop(self, join_timeout: float = 30.0) -> None:
        """Signal all worker threads to stop and join them."""
        if not self._threads:
            return
        self._stop_event.set()
        for thread in self._threads:
            thread.join(timeout=join_timeout)
        self._threads = []
        logger.info("WorkerOrchestrator stopped; all worker threads joined.")
