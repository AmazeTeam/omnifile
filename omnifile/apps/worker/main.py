"""
Worker runtime entry point and pipeline coordinator.

Purpose:
    The runnable worker process. Builds the concrete stage components and
    buffers, wires them into the stage workers and the discovery producer, and
    drives the whole indexing pipeline (start / run loop / graceful shutdown).

Where it fits in the pipeline:
    The single coordinator that ties the producer and the three stage workers
    together. This is the ONLY place that knows about concrete implementations;
    everything else depends on contracts.

Depends on:
    - apps/worker/config.py            (WorkerConfig)
    - apps/worker/discovery_producer.py (DiscoveryProducer)
    - apps/worker/text_workers.py      (Extraction/Embedding/Storage workers)
    - the concrete buffers, extractor, chunker, embedder, metadata DB, vector store
      (constructed here and injected into the workers).

Called by:
    - the OS / process manager (this module is the worker runtime entry point).
    - later: the API layer may launch/monitor this runtime.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from omnifile.apps.worker.config import WorkerConfig
    from omnifile.apps.worker.discovery_producer import DiscoveryProducer


class PipelineCoordinator:
    """
    Responsibility:
        Own the lifecycle of one indexing run: seed discovery, run the stage
        workers concurrently until the pipeline drains, and shut down cleanly.

    Collaborators:
        DiscoveryProducer; ExtractionWorker / EmbeddingWorker / StorageWorker;
        WorkerConfig.

    Expected lifecycle:
        Created once per worker-runtime process. `start()` kicks off a run;
        `shutdown()` stops workers and returns in-flight jobs to their queued
        state (per the interruption-handling design).
    """

    def __init__(
        self,
        producer: "DiscoveryProducer",
        workers: "list",
        config: "WorkerConfig",
    ) -> None:
        """
        Purpose: hold the producer + workers (no work here).
        Inputs: producer, workers (the stage-worker instances), config.
        Outputs: None.
        Called by: main().
        """
        raise NotImplementedError("Implementation pending")

    def start(self, path: "Path", recursive: bool = True) -> None:
        """
        Purpose: begin an indexing run for ``path``.
        Inputs: path (folder to index), recursive.
        Outputs: None.
        Expected behavior:
            # TODO:
            # 1. producer.seed(path, recursive) to enqueue jobs.
            # 2. Start each stage worker (threads/processes per WorkerConfig).
            # 3. Poll workers' run_once() until all queues drain or shutdown.
        Calls: DiscoveryProducer.seed; the stage workers' run_once().
        Called by: main().
        """
        raise NotImplementedError("Implementation pending")

    def shutdown(self) -> None:
        """
        Purpose: stop all workers gracefully.
        Inputs: none. Outputs: None.
        Expected behavior:
            # TODO:
            # 1. Signal workers to stop after their current job.
            # 2. Reset any in-flight job from its *-ing state back to its queued
            #    state so nothing is lost (see interruption handling in the docs).
        Calls: the stage workers.
        Called by: main() / OS shutdown signal.
        """
        raise NotImplementedError("Implementation pending")


def main() -> None:
    """
    Purpose:
        Worker-runtime entry point: load WorkerConfig, construct concrete
        buffers + stage components, build the workers and the DiscoveryProducer,
        create a PipelineCoordinator, and run it.
    Inputs: none (reads configuration/environment).
    Outputs: None.
    Expected behavior:
        # TODO:
        # 1. Load WorkerConfig.
        # 2. Construct JobsBuffer + the three artifact buffers.
        # 3. Construct ExtractionOrchestrator, RecursiveChunker, an EmbeddingService,
        #    PostgresMetadataDB, FaissStore.
        # 4. Build ExtractionWorker / EmbeddingWorker / StorageWorker and a
        #    DiscoveryProducer, injecting the above.
        # 5. Create PipelineCoordinator and call start(...) with the target folder.
    Calls: everything above.
    Called by: the process manager (python -m omnifile.apps.worker.main).
    """
    raise NotImplementedError("Implementation pending")


if __name__ == "__main__":
    main()
