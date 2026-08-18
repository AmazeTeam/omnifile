"""
Composition root for the text indexing engine.

Purpose:
    The ONE place that knows the concrete adapters (pgvector, PostgreSQL, the
    local embedding model) and wires them, together with the buffers, stage
    workers, discovery producer, and orchestrator, into a ready-to-run
    TextIndexingEngine.

    This is what point (1) of the refactor is about: apps must NOT connect the
    pipeline components themselves. They pass a WorkerConfig and get back an engine
    that already knows how discovery -> extraction -> embedding -> storage fit
    together.

Injection:
    Every concrete collaborator can be overridden (embedder, metadata_db,
    vector_store, extractor, chunker, vision_client) so tests can supply fakes or
    a test database without re-implementing the wiring.

Depends on: the concrete module adapters + config/worker.py + config/scheduler.py.
Called by: apps/worker/main.py and apps/scheduler/main.py (thin entry points).
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from omnifile.config.image_analysis import ImageAnalysisConfig
    from omnifile.config.omni import OmniPricingConfig
    from omnifile.config.scheduler import SchedulerConfig
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.chunker.contracts.chunker import IChunker
    from omnifile.modules.embedding.contracts.embedding_service import EmbeddingService
    from omnifile.modules.extractor.domain.extraction_orchestrator import (
        ExtractionOrchestrator,
    )
    from omnifile.modules.image_analysis.contracts.vision_client import IVisionClient
    from omnifile.modules.licensing.contracts.license_store import LicenseStore
    from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.storage.contracts.vector_store import IVectorStore
    from omnifile.modules.text_indexing.application.engine import TextIndexingEngine
    from omnifile.modules.text_indexing.application.housekeeping import HousekeepingWorker


def build_text_indexing_engine(
    config: "WorkerConfig",
    *,
    embedder: "Optional[EmbeddingService]" = None,
    metadata_db: "Optional[MetadataDB]" = None,
    chunk_store: "Optional[ChunkStore]" = None,
    vector_store: "Optional[IVectorStore]" = None,
    extractor: "Optional[ExtractionOrchestrator]" = None,
    chunker: "Optional[IChunker]" = None,
    vision_client: "Optional[IVisionClient]" = None,
    image_config: "Optional[ImageAnalysisConfig]" = None,
    license_store: "Optional[LicenseStore]" = None,
    omni_pricing: "Optional[OmniPricingConfig]" = None,
) -> "TextIndexingEngine":
    """
    Build a fully wired TextIndexingEngine from ``config``.

    Constructs the shared buffers, the stage components (defaulting to the
    production adapters, overridable for tests), and the stage workers + discovery
    producer + orchestrator. Per-stage worker counts come from ``config``, so the
    orchestrator runs that many real threads per stage.
    """
    from omnifile.modules.buffer.infrastructure.buffer import (
        ChunksBuffer,
        ExtractedImagesQueue,
        JobsBuffer,
        MetadataBuffer,
        VectorBuffer,
    )
    from omnifile.modules.discoverer.infrastructure.discoverer import File_Discoverer
    from omnifile.modules.image_analysis.application.image_worker import ImageWorker
    from omnifile.modules.text_indexing.application.admission import AdmissionGate
    from omnifile.modules.text_indexing.application.discovery_producer import (
        DiscoveryProducer,
    )
    from omnifile.modules.text_indexing.application.engine import TextIndexingEngine
    from omnifile.modules.text_indexing.application.stage_workers import (
        EmbeddingWorker,
        ExtractionWorker,
        StorageWorker,
    )
    from omnifile.modules.text_indexing.application.worker_orchestrator import (
        WorkerOrchestrator,
    )

    # All buffers share the same PostgreSQL database as the permanent stores so
    # their cross-table foreign keys (metadata/chunks/vectors/extracted_images
    # -> jobs) are enforced within a single database.
    db_url = config.metadata_database_url
    jobs = JobsBuffer(db_url)
    metadata_buffer = MetadataBuffer(db_url)
    chunks_buffer = ChunksBuffer(db_url)
    vector_buffer = VectorBuffer(db_url)
    extracted_images = ExtractedImagesQueue(db_url)

    if image_config is None:
        from omnifile.config.image_analysis import ImageAnalysisConfig

        image_config = ImageAnalysisConfig()

    # Each production adapter is imported lazily, only when it is NOT injected, so
    # callers that supply their own (e.g. tests with fakes) don't need the heavy
    # deps (sentence-transformers / psycopg / pgvector / openai) installed at all.
    if extractor is None:
        from omnifile.modules.extractor.domain.extraction_orchestrator import (
            ExtractionOrchestrator,
        )

        extractor = ExtractionOrchestrator()
    if chunker is None:
        from omnifile.modules.chunker.infrastructure.chunker import RecursiveChunker

        chunker = RecursiveChunker()
    if embedder is None:
        from omnifile.modules.embedding.infrastructure.local_embedding import (
            LocalEmbeddingService,
        )

        embedder = LocalEmbeddingService(config.embedding_model_name)
    if metadata_db is None:
        from omnifile.modules.metadata_storage.infrastructure.postgres import (
            PostgresMetadataDB,
        )

        metadata_db = PostgresMetadataDB(config.metadata_database_url)
    if chunk_store is None:
        from omnifile.modules.metadata_storage.infrastructure.postgres_chunks import (
            PostgresChunkStore,
        )

        chunk_store = PostgresChunkStore(config.metadata_database_url)
    if vector_store is None:
        from omnifile.modules.storage.infrastructure.vectore_store_repo import PgVectorStore

        # Probe the embedding dimension once so the vectors table is created
        # with the right pgvector column width.
        dimension = len(
            embedder.embed([{"chunk_id": 0, "text": "probe"}], "probe")[0].vector
        )
        vector_store = PgVectorStore(
            dimension=dimension,
            database_url=config.metadata_database_url,
            embedding_model=config.embedding_model_name,
        )

    if vision_client is None:
        from omnifile.modules.image_analysis.infrastructure.openai_vlm import (
            OpenAICompatibleVisionClient,
        )

        vision_client = OpenAICompatibleVisionClient(image_config)

    if omni_pricing is None:
        from omnifile.config.omni import OmniPricingConfig

        omni_pricing = OmniPricingConfig()
    if license_store is None:
        from omnifile.modules.licensing.infrastructure.postgres_license_store import (
            PostgresLicenseStore,
        )

        license_store = PostgresLicenseStore(config.metadata_database_url)

    # ONE gate, shared by the producer, the orchestrator and the engine: pause()
    # on the engine has to close the same gate the workers and discovery ask,
    # or it flips a switch nothing reads.
    gate = AdmissionGate()

    producer = DiscoveryProducer(
        File_Discoverer(), jobs, metadata_buffer, metadata_db, config,
        chunk_store=chunk_store, vector_store=vector_store,
        chunks_buffer=chunks_buffer, vector_buffer=vector_buffer,
        extracted_images=extracted_images, gate=gate,
    )

    # One budget shared by every extraction worker and the engine that resets
    # it, so the ceiling is per *run* rather than per worker or per document.
    from omnifile.config.api import MAX_VLM_CALLS_PER_RUN
    from omnifile.modules.text_indexing.domain.run_budget import RunBudget

    vlm_budget = RunBudget(MAX_VLM_CALLS_PER_RUN)

    stages = [
        (
            ExtractionWorker(
                jobs, chunks_buffer, metadata_buffer, extracted_images,
                extractor, chunker, config, image_config.scratch_dir,
                vector_buffer=vector_buffer, chunk_store=chunk_store,
                vector_store=vector_store, metadata_db=metadata_db,
                vlm_budget=vlm_budget,
            ),
            config.extract_workers,
        ),
        (
            ImageWorker(
                jobs,
                extracted_images,
                chunks_buffer,
                metadata_buffer,
                vision_client,
                chunker,
                config,
                vector_buffer=vector_buffer,
                chunk_store=chunk_store,
                vector_store=vector_store,
            ),
            config.image_analysis_workers,
        ),
        (
            EmbeddingWorker(
                jobs, chunks_buffer, vector_buffer, embedder, config,
                license_store=license_store, pricing=omni_pricing,
            ),
            config.embed_workers,
        ),
        (
            StorageWorker(
                jobs,
                metadata_buffer,
                chunks_buffer,
                vector_buffer,
                metadata_db,
                chunk_store,
                vector_store,
                config,
                license_store=license_store,
                pricing=omni_pricing,
            ),
            config.store_workers,
        ),
    ]
    orchestrator = WorkerOrchestrator(stages, config, gate=gate)
    return TextIndexingEngine(
        producer, orchestrator, jobs, config, extracted_images, gate=gate,
        vlm_budget=vlm_budget,
    )


def build_housekeeper(
    config: "SchedulerConfig",
    database_url: str,
    image_scratch_dir: str = "data/images",
) -> "HousekeepingWorker":
    """Construct a HousekeepingWorker over the shared buffers at ``database_url``."""
    from omnifile.modules.buffer.infrastructure.buffer import (
        ChunksBuffer,
        ExtractedImagesQueue,
        JobsBuffer,
        MetadataBuffer,
        VectorBuffer,
    )
    from omnifile.modules.text_indexing.application.housekeeping import HousekeepingWorker

    jobs = JobsBuffer(database_url)
    metadata_buffer = MetadataBuffer(database_url)
    chunks_buffer = ChunksBuffer(database_url)
    vector_buffer = VectorBuffer(database_url)
    extracted_images = ExtractedImagesQueue(database_url)
    return HousekeepingWorker(
        jobs, metadata_buffer, chunks_buffer, vector_buffer, config,
        extracted_images=extracted_images, image_scratch_dir=image_scratch_dir,
    )
