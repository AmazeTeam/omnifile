"""
Text indexing engine (public entry point of the module).

Purpose:
    The concrete ITextIndexingEngine. Owns one indexing run end to end: it runs
    discovery on its own thread while the WorkerOrchestrator drains the stage
    workers concurrently, so newly discovered files are processed while discovery
    keeps walking deeper folders.

Where it fits:
    This is what apps depend on (through the ITextIndexingEngine port). Apps call
    start/stop/wait/status; they never wire the pipeline stages themselves -- the
    factory (application/factory.py) builds and injects the collaborators.

Concurrency model:
    - start(): launch the orchestrator's worker threads + a discovery thread; return.
    - a run has drained when discovery has finished AND no job is still active
      (has_active_jobs() is False); wait() blocks on exactly that condition.
    - stop(): signal discovery to halt, join it, then stop the worker threads.

Resume:
    Job state lives in PostgreSQL (see buffer/infrastructure/buffer.py), so it
    survives a process restart on its own. start() additionally reclaims any
    job left mid-stage ('extracting'/'embedding'/'storing') by a previous,
    now-dead process back to its 'queued_*' state before launching workers --
    see housekeeping.reclaim_stuck_jobs(). The image pipeline gets the same
    treatment: any extracted-image row left mid-analysis is reclaimed too
    (reclaim_stuck_images()), and any document parked at the image barrier
    whose images had already all finished is released (release_ready_parents())
    -- otherwise it would sit there until a HousekeepingWorker sweep happened
    to run. Together this means stopping the app (or having it killed)
    mid-index and calling start() again later, in a brand new process,
    resumes exactly where it left off: no separate scheduler process required.

Called by:
    - apps/worker/main.py (CLI, via run_blocking()).
    - later: the API layer (start + status polling + stop).
"""
from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING

from omnifile.modules.text_indexing.application.admission import AdmissionGate
from omnifile.modules.text_indexing.contracts.engine import ITextIndexingEngine

if TYPE_CHECKING:
    from pathlib import Path

    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.buffer.contracts.buffer import IImageJobQueue, IJobQueue
    from omnifile.modules.text_indexing.application.discovery_producer import (
        DiscoveryProducer,
    )
    from omnifile.modules.text_indexing.application.worker_orchestrator import (
        WorkerOrchestrator,
    )

logger = logging.getLogger(__name__)


class TextIndexingEngine(ITextIndexingEngine):
    """
    Responsibility:
        Coordinate a concurrent indexing run: discovery thread + worker threads,
        with a drain condition that ties the two together.

    Collaborators:
        DiscoveryProducer (seeds jobs on a thread); WorkerOrchestrator (stage
        worker threads); JobsBuffer (drain/status queries); WorkerConfig.

    Expected lifecycle:
        One engine per worker-runtime process. Built by the factory. ``start`` may
        be called again after the previous run has been ``stop``-ped.
    """

    def __init__(
        self,
        producer: "DiscoveryProducer",
        orchestrator: "WorkerOrchestrator",
        jobs: "IJobQueue",
        config: "WorkerConfig",
        extracted_images: "IImageJobQueue | None" = None,
        gate: "AdmissionGate | None" = None,
        vlm_budget=None,
    ) -> None:
        self._producer = producer
        self._orchestrator = orchestrator
        self._jobs = jobs
        self._config = config
        # The same gate the orchestrator and producer were wired with; the
        # factory passes one instance to all three. A gate built here instead
        # would leave pause() flipping a switch nothing reads.
        self._gate = gate or AdmissionGate()
        # Optional so callers that never touch images (e.g. a fake-heavy unit
        # test wiring the engine directly) don't need to supply one; the
        # factory always does. Resume support for the image pipeline (below)
        # is skipped when absent instead of raising.
        self._extracted_images = extracted_images

        self._discovery_thread: threading.Thread | None = None
        self._discovery_done = threading.Event()
        self._discovery_stop = threading.Event()
        self._enqueued = 0  # jobs discovery seeded in the current/last run
        # Shared with the extraction workers (factory passes one instance).
        # Reset in start() so the ceiling is per run: without the reset a
        # long-lived process would exhaust it once and analyse no images
        # ever again.
        self._vlm_budget = vlm_budget

    def start(self, path: "Path", recursive: bool = True) -> None:
        """Launch worker threads + a discovery thread for ``path``. Non-blocking."""
        if self._discovery_thread is not None and self._discovery_thread.is_alive():
            raise RuntimeError("TextIndexingEngine is already running; stop() first.")

        self._discovery_done.clear()
        self._discovery_stop.clear()
        self._enqueued = 0
        if self._vlm_budget is not None:
            self._vlm_budget.reset()

        # Resume support: a job can only be 'extracting'/'embedding'/'storing'
        # while a worker thread from a *currently running* engine holds it --
        # since start() just refused to run if one is already live, any job
        # still sitting in one of those states is necessarily left over from a
        # previous process that stopped or was killed mid-stage. Reclaim it to
        # its 'queued_*' state immediately so it resumes in this run, rather
        # than waiting on the scheduler's stuck-job timeout (which may not
        # even be running).
        from omnifile.modules.text_indexing.application.housekeeping import (
            reclaim_stuck_images,
            reclaim_stuck_jobs,
            release_ready_parents,
        )

        reclaimed = reclaim_stuck_jobs(self._jobs)
        if reclaimed:
            logger.info("Resuming: reclaimed %d job(s) left mid-stage by a previous run.", reclaimed)

        # Same resume treatment for the image pipeline: a stuck extracted-image
        # row is reclaimed to queued, and any document parked at the barrier
        # whose images had already all finished (but never got the final
        # release call, e.g. the process died right after) is released now.
        if self._extracted_images is not None:
            reclaimed_images = reclaim_stuck_images(self._extracted_images)
            if reclaimed_images:
                logger.info(
                    "Resuming: reclaimed %d image(s) left mid-analysis by a previous run.",
                    reclaimed_images,
                )
            released = release_ready_parents(self._jobs)
            if released:
                logger.info(
                    "Resuming: released %d document(s) whose images had already finished.",
                    released,
                )

        # Workers start first so they are ready to claim jobs the moment discovery
        # enqueues them (concurrent processing, not a discovery pre-pass).
        self._orchestrator.start()

        self._discovery_thread = threading.Thread(
            target=self._run_discovery,
            args=(path, recursive),
            name="DiscoveryProducer",
            daemon=True,
        )
        self._discovery_thread.start()
        logger.info("TextIndexingEngine started for %s (recursive=%s).", path, recursive)

    def _run_discovery(self, path: "Path", recursive: bool) -> None:
        """Discovery-thread body: stream jobs into the queue, then flag completion."""
        try:
            self._enqueued = self._producer.seed(
                path, recursive, stop_event=self._discovery_stop
            )
        except Exception:  # noqa: BLE001 - never leave wait() blocked on a crash
            logger.exception("Discovery failed for %s", path)
        finally:
            self._discovery_done.set()

    def _drained(self) -> bool:
        """A run is drained once discovery has finished and no job is still active."""
        return self._discovery_done.is_set() and not self._jobs.has_active_jobs()

    def wait(self, poll_interval: float = 0.1) -> None:
        """Block until the current run has drained (discovery done + no active jobs)."""
        while not self._drained():
            time.sleep(poll_interval)

    def stop(self) -> None:
        """Graceful shutdown: halt discovery, then stop and join the worker threads."""
        self._discovery_stop.set()
        if self._discovery_thread is not None:
            self._discovery_thread.join(timeout=30.0)
            self._discovery_thread = None
        self._orchestrator.stop()
        logger.info("TextIndexingEngine stopped.")

    def pause(self) -> None:
        """Stop claiming new work; let everything in flight finish.

        Not a stop: the worker threads stay alive and job state is untouched,
        so resuming costs nothing and no recovery pass is needed. Safe to call
        when no run is active -- the gate simply stays closed until resume(),
        which also means a run started while paused waits rather than racing.
        """
        self._gate.pause()

    def resume(self) -> None:
        """Start claiming work again. Idempotent."""
        self._gate.resume()

    def update_vision_client(self, vision_client) -> None:
        """Swap the VLM client the running ImageWorker uses, live.

        Lets a Settings VLM change take effect on this already-running engine
        immediately, instead of only on the backend's next start -- see
        ImageWorker.set_vision_client's docstring for why a plain
        reassignment is safe without pausing. No-op if this engine was built
        without an image-analysis stage (defensive; the factory always wires
        one for the real desktop/cloud paths).
        """
        from omnifile.modules.image_analysis.application.image_worker import ImageWorker

        worker = self._orchestrator.find_stage(ImageWorker)
        if worker is not None:
            worker.set_vision_client(vision_client)

    def update_embedder(self, embedder) -> None:
        """Swap the embedder the running EmbeddingWorker uses, live.

        Same reasoning as ``update_vision_client``. Callers are responsible
        for the embedding-dimension guard (see /settings/embedding's
        empty-index check) -- this method only swaps the reference, it does
        not validate compatibility with the existing vector store. See
        ``update_vector_store`` below -- an embedding-model change needs
        both calls, not just this one, or StorageWorker keeps writing
        through a PgVectorStore instance with the old dimension cached.
        """
        from omnifile.modules.text_indexing.application.stage_workers import (
            EmbeddingWorker,
        )

        worker = self._orchestrator.find_stage(EmbeddingWorker)
        if worker is not None:
            worker.set_embedder(embedder)

    def update_vector_store(self, vector_store) -> None:
        """Swap the vector store the running StorageWorker uses, live.

        Same reasoning as ``update_embedder``. Must be called alongside it
        whenever the embedding model changes: StorageWorker's own
        PgVectorStore instance has the *old* dimension cached in memory
        even after the underlying table's column has been widened by a
        freshly-constructed PgVectorStore elsewhere (see
        /settings/embedding) -- without this, every subsequent vector write
        fails with a dimension mismatch instead of silently corrupting
        anything, but it still fails.
        """
        from omnifile.modules.text_indexing.application.stage_workers import (
            StorageWorker,
        )

        worker = self._orchestrator.find_stage(StorageWorker)
        if worker is not None:
            worker.set_vector_store(vector_store)

    def status(self) -> dict:
        """Return a {job_status: count} snapshot plus whether discovery is finished."""
        counts = self._jobs.status_counts()
        return {
            "counts": counts,
            "enqueued": self._enqueued,
            # Surfaced so a truncated run is visible rather than looking
            # like a document that simply had no images.
            "vlmCallsUsed": self._vlm_budget.used if self._vlm_budget else 0,
            "vlmCallsLimit": self._vlm_budget.limit if self._vlm_budget else 0,
            "discovery_done": self._discovery_done.is_set(),
            "active": self._jobs.has_active_jobs(),
            "paused": self._gate.is_paused,
        }

    def run_blocking(self, path: "Path", recursive: bool = True) -> dict:
        """
        Convenience for one-shot callers (CLI / tests): start, wait until drained,
        then stop the threads, returning the final status snapshot.

        The service-style start/stop/wait/status API above is the primitive; this
        just composes it for the common "index this folder and tell me when done"
        case so the caller does not manage threads itself.
        """
        self.start(path, recursive)
        self.wait()
        final = self.status()
        self.stop()
        return final
