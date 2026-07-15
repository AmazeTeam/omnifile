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

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from omnifile.apps.worker.config import WorkerConfig
    from omnifile.apps.worker.discovery_producer import DiscoveryProducer

logger = logging.getLogger(__name__)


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
        self._producer = producer
        self._workers = list(workers)
        self._config = config
        self._stop = False

    def start(self, path: "Path", recursive: bool = True) -> int:
        """
        Begin an indexing run for ``path``.

        Seeds discovery, then polls every stage worker's ``run_once`` in a round
        until a full pass makes no progress -- i.e. every queue has drained --
        or ``shutdown()`` is requested. Returns the number of jobs enqueued.

        Stage workers only ever advance one job per ``run_once`` and hand off via
        the Jobs Buffer, so a single-threaded round-robin drains the whole
        pipeline deterministically; ``*_workers`` counts in the config let a
        stage be polled more than once per round.
        """
        self._stop = False
        enqueued = self._producer.seed(path, recursive)

        # How many times to poll each stage per round (concurrency knob).
        rounds = self._worker_rounds()

        while not self._stop:
            progressed = False
            for worker, times in rounds:
                for _ in range(times):
                    if self._stop:
                        break
                    if worker.run_once():
                        progressed = True
            if not progressed:
                break  # every queue is empty -> the run has drained

        logger.info("Indexing run finished (%d jobs seeded).", enqueued)
        return enqueued

    def _worker_rounds(self) -> "list":
        """Pair each worker with how many times to poll it per round."""
        counts = {
            "ExtractionWorker": self._config.extract_workers,
            "EmbeddingWorker": self._config.embed_workers,
            "StorageWorker": self._config.store_workers,
        }
        return [
            (worker, max(1, int(counts.get(type(worker).__name__, 1))))
            for worker in self._workers
        ]

    def shutdown(self) -> None:
        """
        Signal the run loop to stop after the current ``run_once``.

        Any job left mid-stage (in a ``*-ing`` state) is recovered by the
        HousekeepingWorker, which resets stuck jobs back to their ``queued_*``
        state, so nothing is lost on an abrupt stop.
        """
        self._stop = True


def build_coordinator(config: "WorkerConfig") -> "PipelineCoordinator":
    """
    Construct the concrete pipeline (the ONLY place that knows implementations).

    Wires the shared SQLite buffers, the stage components, and the three stage
    workers + DiscoveryProducer into a PipelineCoordinator. Kept separate from
    ``main()`` so a target folder / lifecycle can be driven differently (e.g. by
    the API layer) without duplicating the wiring.
    """
    from omnifile.apps.worker.discovery_producer import DiscoveryProducer
    from omnifile.apps.worker.text_workers import (
        EmbeddingWorker,
        ExtractionWorker,
        StorageWorker,
    )
    from omnifile.modules.buffer.infrastructure.buffer import (
        ChunksBuffer,
        JobsBuffer,
        MetadataBuffer,
        VectorBuffer,
    )
    from omnifile.modules.chunker.infrastructure.chunker import RecursiveChunker
    from omnifile.modules.discoverer.infrastructure.discoverer import File_Discoverer
    from omnifile.modules.embedding.infrastructure.local_embedding import (
        LocalEmbeddingService,
    )
    from omnifile.modules.extractor.domain.extraction_orchestrator import (
        ExtractionOrchestrator,
    )
    from omnifile.modules.metadata_storage.infrastructure.postgres import (
        PostgresMetadataDB,
    )
    from omnifile.modules.storage.infrastructure.vectore_store_repo import FaissStore

    # All four buffers share one SQLite file so their cross-table foreign keys
    # (metadata/chunks/vectors -> jobs) are enforced within a single database.
    db_path = config.buffers_db_path
    jobs = JobsBuffer(db_path)
    metadata_buffer = MetadataBuffer(db_path)
    chunks_buffer = ChunksBuffer(db_path)
    vector_buffer = VectorBuffer(db_path)

    extractor = ExtractionOrchestrator()
    chunker = RecursiveChunker()
    embedder = LocalEmbeddingService(config.embedding_model_name)
    metadata_db = PostgresMetadataDB(config.metadata_database_url)

    # Probe the embedding dimension once so the FAISS index is created correctly.
    dimension = len(embedder.embed([{"chunk_id": 0, "text": "probe"}], "probe")[0].vector)
    vector_store = FaissStore(
        dimension=dimension,
        index_dir=config.faiss_index_dir,
        embedding_model=config.embedding_model_name,
    )

    discoverer = File_Discoverer()
    producer = DiscoveryProducer(discoverer, jobs, metadata_buffer, config)
    workers = [
        ExtractionWorker(jobs, chunks_buffer, metadata_buffer, extractor, chunker, config),
        EmbeddingWorker(jobs, chunks_buffer, vector_buffer, embedder, config),
        StorageWorker(jobs, metadata_buffer, vector_buffer, metadata_db, vector_store, config),
    ]
    return PipelineCoordinator(producer, workers, config)


def main() -> None:
    """
    Worker-runtime entry point.

    Usage: ``python -m omnifile.apps.worker.main <folder-to-index> [--no-recursive]``

    Loads WorkerConfig, builds the concrete pipeline, and runs one indexing pass
    over the target folder.
    Called by: the process manager.
    """
    import sys
    from pathlib import Path

    from omnifile.apps.worker.config import WorkerConfig

    logging.basicConfig(level=logging.INFO)

    args = [a for a in sys.argv[1:]]
    recursive = "--no-recursive" not in args
    positional = [a for a in args if not a.startswith("--")]
    if not positional:
        raise SystemExit(
            "usage: python -m omnifile.apps.worker.main <folder> [--no-recursive]"
        )
    target = Path(positional[0])

    config = WorkerConfig()
    coordinator = build_coordinator(config)
    coordinator.start(target, recursive=recursive)


if __name__ == "__main__":
    main()
