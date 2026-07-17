"""
REAL end-to-end integration test for the text indexing pipeline.

No mocks, no fakes. Every collaborator is the production implementation:

    * real files on disk (.txt, .md and a genuine PDF built with PyMuPDF),
    * real discovery -> extraction -> chunking,
    * real sentence-transformers embeddings (all-MiniLM-L6-v2),
    * a real FAISS index persisted to disk,
    * the real PostgreSQL metadata database, and
    * the real HousekeepingWorker cleanup.

The PostgreSQL-backed tests require a running server. Set

    METADATA_DATABASE_URL=postgresql://postgres:<pw>@localhost:5432/omnifile_test

before running; without it the module is skipped (same convention as
tests/unit/test_metadata_storage.py). The embedding model is loaded once for
the whole module.
"""
from __future__ import annotations

import os
from pathlib import Path

import fitz  # PyMuPDF
import numpy as np
import pytest

from omnifile.config.scheduler import SchedulerConfig
from omnifile.apps.scheduler.housekeeping import HousekeepingWorker
from omnifile.config.worker import WorkerConfig
from omnifile.apps.worker.discovery_producer import DiscoveryProducer
from omnifile.apps.worker.main import PipelineCoordinator
from omnifile.apps.worker.text_workers import (
    EmbeddingWorker,
    ExtractionWorker,
    StorageWorker,
    chunk_vector_id,
)
from omnifile.modules.buffer.infrastructure.buffer import (
    ChunksBuffer,
    JobsBuffer,
    MetadataBuffer,
    VectorBuffer,
)
from omnifile.modules.chunker.infrastructure.chunker import RecursiveChunker
from omnifile.modules.shared.schemas import JobStatus
from omnifile.modules.discoverer.infrastructure.discoverer import File_Discoverer
from omnifile.modules.embedding.infrastructure.local_embedding import (
    LocalEmbeddingService,
)
from omnifile.modules.extractor.domain.extraction_orchestrator import (
    ExtractionOrchestrator,
)
from omnifile.modules.metadata_storage.infrastructure.postgres import PostgresMetadataDB

# This test talks to a REAL PostgreSQL server. No credentials are hard-coded:
# point it at your own local instance by setting METADATA_DATABASE_URL before
# running, e.g. (bash)     export METADATA_DATABASE_URL="postgresql://USER:PASSWORD@localhost:5432/omnifile_test"
#              (PowerShell) $env:METADATA_DATABASE_URL = "postgresql://USER:PASSWORD@localhost:5432/omnifile_test"
# When the variable is unset the whole module is skipped, so a plain `pytest`
# still passes without a database. Create the empty `omnifile_test` database
# first; the schema is created automatically on first connect.
DATABASE_URL = os.environ.get("METADATA_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="METADATA_DATABASE_URL not set; set it to a running PostgreSQL to run the real pipeline test",
)


@pytest.fixture(scope="module")
def embedder() -> LocalEmbeddingService:
    """Load the real embedding model once for the module (it is expensive)."""
    return LocalEmbeddingService(WorkerConfig().embedding_model_name)


@pytest.fixture
def metadata_db() -> PostgresMetadataDB:
    """Real PostgreSQL adapter; skip cleanly if the server is unreachable."""
    try:
        return PostgresMetadataDB(DATABASE_URL)
    except Exception as exc:  # pragma: no cover - env dependent
        pytest.skip(f"PostgreSQL unavailable: {exc}")


@pytest.fixture
def cleanup_jobs(metadata_db: PostgresMetadataDB):
    """Track job_ids written during a test and delete their Postgres rows after."""
    created: list[str] = []
    yield created
    for job_id in created:
        try:
            metadata_db.delete_by_job_id(job_id)
        except Exception:  # pragma: no cover - best effort
            pass


def _make_sample_files(folder: Path) -> None:
    (folder / "readme.txt").write_text(
        "OmniFile turns unstructured files into searchable knowledge. It ingests "
        "documents, extracts their content, and stores embeddings so users can "
        "find information with semantic search.",
        encoding="utf-8",
    )
    (folder / "architecture.md").write_text(
        "# Architecture\n\nThe indexing pipeline runs four independent stages: "
        "discovery, content extraction, embedding generation, and persistence. "
        "Metadata lives in PostgreSQL; vector embeddings live in a FAISS index.",
        encoding="utf-8",
    )
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "Retrieval Engine\n\nThe retrieval engine performs semantic, lexical, and "
        "hybrid search over indexed documents. It ranks results and builds "
        "citations for the agentic layer.",
        fontsize=12,
    )
    doc.save(str(folder / "engine.pdf"))
    doc.close()


def _build_pipeline(tmp_path: Path, embedder: LocalEmbeddingService, metadata_db):
    from omnifile.modules.storage.infrastructure.vectore_store_repo import FaissStore

    db_path = str(tmp_path / "buffers.db")
    faiss_dir = str(tmp_path / "faiss")
    config = WorkerConfig(
        buffers_db_path=db_path,
        faiss_index_dir=faiss_dir,
        metadata_database_url=DATABASE_URL,
        embed_batch_size=16,
    )

    jobs = JobsBuffer(db_path)
    metadata_buffer = MetadataBuffer(db_path)
    chunks_buffer = ChunksBuffer(db_path)
    vector_buffer = VectorBuffer(db_path)

    # Real FAISS index sized to the real model's embedding dimension.
    dim = len(embedder.embed([{"chunk_id": 0, "text": "probe"}], "probe")[0].vector)
    vector_store = FaissStore(
        dimension=dim,
        index_dir=faiss_dir,
        embedding_model=config.embedding_model_name,
    )

    producer = DiscoveryProducer(File_Discoverer(), jobs, metadata_buffer, config)
    workers = [
        ExtractionWorker(
            jobs, chunks_buffer, metadata_buffer,
            ExtractionOrchestrator(), RecursiveChunker(), config,
        ),
        EmbeddingWorker(jobs, chunks_buffer, vector_buffer, embedder, config),
        StorageWorker(
            jobs, metadata_buffer, vector_buffer, metadata_db, vector_store, config
        ),
    ]
    coordinator = PipelineCoordinator(producer, workers, config)
    return {
        "coordinator": coordinator,
        "jobs": jobs,
        "metadata_buffer": metadata_buffer,
        "chunks_buffer": chunks_buffer,
        "vector_buffer": vector_buffer,
        "vector_store": vector_store,
    }


def test_pipeline_discovery_to_storage_then_cleanup(tmp_path, embedder, metadata_db, cleanup_jobs):
    docs = tmp_path / "corpus"
    docs.mkdir()
    _make_sample_files(docs)

    p = _build_pipeline(tmp_path, embedder, metadata_db)
    coordinator, jobs = p["coordinator"], p["jobs"]

    # ── Run the real pipeline end to end ──────────────────────────────────
    enqueued = coordinator.start(docs, recursive=True)
    assert enqueued == 3  # readme.txt + architecture.md + engine.pdf

    done = jobs.list_by_status(JobStatus.DONE.value)
    assert len(done) == 3
    job_ids = [j["job_id"] for j in done]
    cleanup_jobs.extend(job_ids)  # ensure Postgres rows are removed afterwards

    # ── Real metadata persisted in PostgreSQL (read back through the DB) ───
    by_name = {}
    for job_id in job_ids:
        record = metadata_db.get_by_job_id(job_id)
        assert record is not None, f"no Postgres row for {job_id}"
        by_name[record.basic.name] = record

    assert set(by_name) == {"readme", "architecture", "engine"}
    # The extractor inferred real content-derived metadata.
    assert by_name["engine"].basic.extension == "pdf"
    assert by_name["engine"].inferred.page_count == 1  # single-page PDF above
    for record in by_name.values():
        assert record.inferred.summary  # a real summary was stored

    # ── Real vectors: one per chunk, all in the on-disk FAISS index ───────
    total_chunks = sum(len(p["chunks_buffer"].get_by_job_id(j)) for j in job_ids)
    total_vectors = sum(len(p["vector_buffer"].get_by_job_id(j)) for j in job_ids)
    assert total_chunks > 0
    assert total_vectors == total_chunks
    assert p["vector_store"].size == total_chunks
    assert p["vector_store"].dimension == 384  # all-MiniLM-L6-v2
    assert (tmp_path / "faiss" / "index.faiss").exists()

    # Map vector ids back to their source chunk before cleanup releases them.
    id_to_source = {}
    for job in done:
        fname = Path(job["file_path"]).name
        for ch in p["chunks_buffer"].get_by_job_id(job["job_id"]):
            id_to_source[chunk_vector_id(job["job_id"], ch["chunk_index"])] = fname

    # ── A real semantic query returns the most relevant document first ────
    query = "How does semantic search and the retrieval engine work?"
    qvec = np.array(
        embedder.embed([{"chunk_id": 0, "text": query}], "q")[0].vector,
        dtype=np.float32,
    )
    ids, scores = p["vector_store"].search(qvec, top_k=3)
    assert len(ids) == total_chunks
    top_source = id_to_source[int(ids[0])]
    assert top_source == "engine.pdf"  # the retrieval-engine doc wins
    assert float(scores[0]) > 0.3  # a genuine, meaningful similarity

    # ── Real housekeeping cleanup releases buffers, keeps permanent stores ─
    housekeeper = HousekeepingWorker(
        jobs,
        p["metadata_buffer"],
        p["chunks_buffer"],
        p["vector_buffer"],
        SchedulerConfig(done_retention_seconds=0.0),
    )
    housekeeper.sweep()

    for job_id in job_ids:
        assert p["chunks_buffer"].get_by_job_id(job_id) == []
        assert p["vector_buffer"].get_by_job_id(job_id) == []
        assert p["metadata_buffer"].get_by_job_id(job_id) == []

    # Permanent stores survive cleanup.
    assert p["vector_store"].size == total_chunks
    for job_id in job_ids:
        assert metadata_db.get_by_job_id(job_id) is not None
    assert len(jobs.list_by_status(JobStatus.DONE.value)) == 3


def test_reindexing_same_folder_is_idempotent(tmp_path, embedder, metadata_db, cleanup_jobs):
    docs = tmp_path / "corpus"
    docs.mkdir()
    _make_sample_files(docs)

    p = _build_pipeline(tmp_path, embedder, metadata_db)
    coordinator = p["coordinator"]

    assert coordinator.start(docs, recursive=True) == 3
    cleanup_jobs.extend(
        j["job_id"] for j in p["jobs"].list_by_status(JobStatus.DONE.value)
    )
    # A second run over the same folder enqueues nothing new (dedup by path).
    assert coordinator.start(docs, recursive=True) == 0


def test_extraction_failure_is_recorded_and_retried(tmp_path, embedder, metadata_db):
    docs = tmp_path / "bad"
    docs.mkdir()
    # A .pdf whose bytes are not a valid PDF -> the real extractor raises -> FAILED.
    (docs / "broken.pdf").write_bytes(b"this is not a real pdf file")

    p = _build_pipeline(tmp_path, embedder, metadata_db)
    coordinator, jobs = p["coordinator"], p["jobs"]

    assert coordinator.start(docs, recursive=True) == 1

    failed = jobs.list_by_status(JobStatus.FAILED.value)
    assert len(failed) == 1
    assert failed[0]["error_code"] is not None

    # Housekeeping re-queues the retryable failure back to its stage with backoff.
    housekeeper = HousekeepingWorker(
        jobs, p["metadata_buffer"], p["chunks_buffer"], p["vector_buffer"],
        SchedulerConfig(),
    )
    housekeeper.sweep()

    requeued = jobs.list_by_status(JobStatus.QUEUED_EXTRACT.value)
    assert len(requeued) == 1
    assert int(requeued[0]["retry_count"]) == 1
    assert requeued[0]["retry_after"] is not None
