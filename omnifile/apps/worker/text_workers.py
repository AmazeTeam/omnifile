"""
Text-pipeline stage workers.

Purpose:
    Consumer loops that advance a single indexing job through exactly one
    pipeline stage. Each worker claims a job from the Jobs Buffer *by status*,
    runs one stage using the existing stage components, writes that stage's
    artifacts to the appropriate buffer, and advances the job's status.

Where it fits in the pipeline:
    Discovery --> [ExtractionWorker] --> [EmbeddingWorker] --> [StorageWorker] --> done
    queued_extract -> extracting -> queued_embed -> embedding -> queued_store -> storing -> done

Depends on (existing components -- do not reimplement):
    - buffer.contracts.buffer.IJobQueue          (JobsBuffer): claim/advance jobs
    - buffer.contracts.buffer.IArtifactBuffer     (Metadata/Chunks/Vector buffers)
    - config.schemas.JobStatus                    : status vocabulary
    - extractor.domain.extraction_orchestrator.ExtractionOrchestrator
    - chunker.contracts.chunker.IChunker
    - embedding.contracts.embedding_service.EmbeddingService
    - metadata_storage.contracts.metadata_db.MetadataDB
    - storage.contracts.vector_store.IVectorStore

Called by:
    - apps/worker/main.py (PipelineCoordinator) constructs and polls these.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from omnifile.apps.worker.config import WorkerConfig
    from omnifile.modules.buffer.contracts.buffer import IArtifactBuffer, IJobQueue
    from omnifile.modules.chunker.contracts.chunker import IChunker
    from omnifile.modules.embedding.contracts.embedding_service import EmbeddingService
    from omnifile.modules.extractor.domain.extraction_orchestrator import (
        ExtractionOrchestrator,
    )
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.storage.contracts.vector_store import IVectorStore


class ExtractionWorker:
    """
    Responsibility:
        Advance one job from ``queued_extract`` to ``queued_embed``: extract the
        file's content, chunk it, and record chunks + inferred metadata.

    Collaborators:
        JobsBuffer (IJobQueue); ChunksBuffer & MetadataBuffer (IArtifactBuffer);
        ExtractionOrchestrator; IChunker.

    Expected lifecycle:
        Long-lived; created by the PipelineCoordinator and polled in a loop
        until shutdown.
    """

    def __init__(
        self,
        jobs: "IJobQueue",
        chunks_buffer: "IArtifactBuffer",
        metadata_buffer: "IArtifactBuffer",
        extractor: "ExtractionOrchestrator",
        chunker: "IChunker",
        config: "WorkerConfig",
    ) -> None:
        """
        Purpose:
            Inject collaborators (no work performed here).
        Inputs:
            jobs, chunks_buffer, metadata_buffer, extractor, chunker, config.
        Outputs: None.
        Called by: apps/worker/main.py (PipelineCoordinator).
        """
        raise NotImplementedError("Implementation pending")

    def run_once(self) -> bool:
        """
        Purpose:
            Process exactly one queued extraction job, if one is available.
        Inputs: none.
        Outputs:
            bool -- True if a job was claimed and handled (success or recorded
            failure); False if the queue had no ``queued_extract`` job.
        Expected behavior:
            # TODO:
            # 1. Claim: jobs.claim_next(JobStatus.QUEUED_EXTRACT, JobStatus.EXTRACTING).
            # 2. If nothing claimed, return False.
            # 3. Read the file path from the job record.
            # 4. Run the extractor, then the chunker, to produce chunks.
            # 5. Write chunks to chunks_buffer and inferred metadata to metadata_buffer.
            # 6. Advance the job to JobStatus.QUEUED_EMBED.
            # 7. On error, mark JobStatus.FAILED with error_code/error_msg (see error_policies).
            # Do NOT write the algorithm here -- implementation pending.
        Calls: IJobQueue, ExtractionOrchestrator, IChunker, IArtifactBuffer.
        Called by: PipelineCoordinator loop.
        """
        raise NotImplementedError("Implementation pending")


class EmbeddingWorker:
    """
    Responsibility:
        Advance one job from ``queued_embed`` to ``queued_store``: embed the
        job's chunks and record the resulting vectors.

    Collaborators:
        JobsBuffer (IJobQueue); ChunksBuffer (read) & VectorBuffer (write)
        (IArtifactBuffer); EmbeddingService.

    Expected lifecycle:
        Long-lived; created by the PipelineCoordinator and polled until shutdown.
    """

    def __init__(
        self,
        jobs: "IJobQueue",
        chunks_buffer: "IArtifactBuffer",
        vector_buffer: "IArtifactBuffer",
        embedder: "EmbeddingService",
        config: "WorkerConfig",
    ) -> None:
        """
        Purpose: inject collaborators (no work here).
        Inputs: jobs, chunks_buffer, vector_buffer, embedder, config.
        Outputs: None.
        Called by: apps/worker/main.py (PipelineCoordinator).
        """
        raise NotImplementedError("Implementation pending")

    def run_once(self) -> bool:
        """
        Purpose: process exactly one queued embedding job, if available.
        Inputs: none.
        Outputs: bool -- True if a job was handled, False if none available.
        Expected behavior:
            # TODO:
            # 1. Claim: jobs.claim_next(JobStatus.QUEUED_EMBED, JobStatus.EMBEDDING).
            # 2. If nothing claimed, return False.
            # 3. Load the job's chunks from chunks_buffer.
            # 4. Embed them via the EmbeddingService (respect embed_batch_size).
            # 5. Write vectors to vector_buffer, keyed to their chunks.
            # 6. Advance the job to JobStatus.QUEUED_STORE.
            # 7. On error, mark JobStatus.FAILED + error_code/error_msg.
        Calls: IJobQueue, IArtifactBuffer, EmbeddingService.
        Called by: PipelineCoordinator loop.
        """
        raise NotImplementedError("Implementation pending")


class StorageWorker:
    """
    Responsibility:
        Advance one job from ``queued_store`` to ``done``: persist the job's
        metadata and vectors to permanent storage, then release buffered data.

    Collaborators:
        JobsBuffer (IJobQueue); MetadataBuffer & VectorBuffer (read)
        (IArtifactBuffer); MetadataDB; IVectorStore.

    Expected lifecycle:
        Long-lived; created by the PipelineCoordinator and polled until shutdown.
    """

    def __init__(
        self,
        jobs: "IJobQueue",
        metadata_buffer: "IArtifactBuffer",
        vector_buffer: "IArtifactBuffer",
        metadata_db: "MetadataDB",
        vector_store: "IVectorStore",
        config: "WorkerConfig",
    ) -> None:
        """
        Purpose: inject collaborators (no work here).
        Inputs: jobs, metadata_buffer, vector_buffer, metadata_db, vector_store, config.
        Outputs: None.
        Called by: apps/worker/main.py (PipelineCoordinator).
        """
        raise NotImplementedError("Implementation pending")

    def run_once(self) -> bool:
        """
        Purpose: process exactly one queued storage job, if available.
        Inputs: none.
        Outputs: bool -- True if a job was handled, False if none available.
        Expected behavior:
            # TODO:
            # 1. Claim: jobs.claim_next(JobStatus.QUEUED_STORE, JobStatus.STORING).
            # 2. If nothing claimed, return False.
            # 3. Read this job's metadata + vectors from their buffers.
            # 4. Upsert metadata into MetadataDB and vectors into IVectorStore
            #    (atomic / idempotent, per the persistence spec).
            # 5. Advance the job to JobStatus.DONE.
            # 6. Buffered artifacts are cleaned up by Housekeeping once done.
            # 7. On error, mark JobStatus.FAILED + error_code/error_msg.
        Calls: IJobQueue, IArtifactBuffer, MetadataDB, IVectorStore.
        Called by: PipelineCoordinator loop.
        """
        raise NotImplementedError("Implementation pending")
