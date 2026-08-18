"""
REAL end-to-end integration test for the text indexing pipeline.

No mocks, no fakes. Every collaborator is the production implementation:

    * real files on disk (.txt, .md and a genuine PDF built with PyMuPDF),
    * real discovery -> extraction -> chunking,
    * real sentence-transformers embeddings (all-MiniLM-L6-v2),
    * the real PostgreSQL database (buffers + metadata + chunks + pgvector), and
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

import pymupdf  # PyMuPDF
import numpy as np
import pytest

from omnifile.config.scheduler import SchedulerConfig
from omnifile.config.worker import WorkerConfig
from omnifile.modules.text_indexing.application.factory import (
    build_text_indexing_engine,
)
from omnifile.modules.text_indexing.application.housekeeping import HousekeepingWorker
from omnifile.modules.licensing.infrastructure.null_license_store import NullLicenseStore
from omnifile.modules.text_indexing.application.stage_workers import chunk_vector_id
from omnifile.modules.buffer.infrastructure.buffer import (
    ChunksBuffer,
    JobsBuffer,
    MetadataBuffer,
    VectorBuffer,
)
from omnifile.modules.shared.schemas import JobStatus
from omnifile.modules.embedding.infrastructure.local_embedding import (
    LocalEmbeddingService,
)
from omnifile.modules.metadata_storage.infrastructure.postgres import PostgresMetadataDB
from omnifile.modules.metadata_storage.infrastructure.postgres_chunks import (
    PostgresChunkStore,
)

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
    """Track job_ids written during a test and delete their Postgres rows after.

    Deleting the metadata row cascades to chunks (FK ON DELETE CASCADE), so
    this alone releases the permanent metadata+chunk record. The vectors table
    has no FK to chunks (see shared/postgres_init.py -- IVectorStore is
    deliberately decoupled from ChunkStore), so a test that adds vectors must
    remove them itself. The jobs buffer row is likewise separate (no FK to
    metadata) and now lives in the same shared database as every other test in
    this module, so it is deleted explicitly too -- otherwise DONE rows from
    one test would inflate the job counts the next test asserts on.
    """
    created: list[str] = []
    yield created
    jobs = JobsBuffer(DATABASE_URL)
    for job_id in created:
        try:
            metadata_db.delete_by_job_id(job_id)
        except Exception:  # pragma: no cover - best effort
            pass
        try:
            jobs.delete_by_job_id(job_id)
        except Exception:  # pragma: no cover - best effort
            pass


class _NoVisionClient:
    """Vision client stub: this module's fixtures build no images, so analyze()
    is never reached; it exists only to keep the engine build off the network."""

    def analyze(self, image_path):
        from omnifile.modules.shared.schemas import ImageAnalysis

        return ImageAnalysis(caption="", text="", indexable=False)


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
        "Metadata, chunk text, and vector embeddings all live in PostgreSQL.",
        encoding="utf-8",
    )
    doc = pymupdf.open()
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
    from omnifile.modules.storage.infrastructure.vectore_store_repo import PgVectorStore

    config = WorkerConfig(
        metadata_database_url=DATABASE_URL,
        embed_batch_size=16,
    )

    # Real pgvector table sized to the real model's embedding dimension.
    dim = len(embedder.embed([{"chunk_id": 0, "text": "probe"}], "probe")[0].vector)
    vector_store = PgVectorStore(
        dimension=dim,
        database_url=DATABASE_URL,
        embedding_model=config.embedding_model_name,
    )

    chunk_store = PostgresChunkStore(DATABASE_URL)

    # The module wires the whole pipeline; the test only injects the real
    # collaborators it wants to inspect (embedder / metadata_db / chunk_store /
    # vector_store).
    engine = build_text_indexing_engine(
        config,
        embedder=embedder,
        metadata_db=metadata_db,
        chunk_store=chunk_store,
        vector_store=vector_store,
        # These sample files carry no embedded images, so the vision client is
        # never called; inject a stub so the test needs no VLM/openai/network.
        vision_client=_NoVisionClient(),
        # This suite exercises discovery/extraction/embedding/storage, not
        # Omni licensing. license_store=None would mean "use the real
        # default" (build_text_indexing_engine constructs an actually-
        # metered PostgresLicenseStore against this same test database,
        # same as metadata_db/chunk_store/vector_store's None-means-default
        # convention) -- explicitly inject the no-op adapter instead, same
        # pattern as _NoVisionClient just above.
        license_store=NullLicenseStore(),
    )

    # Independent buffer handles over the SAME PostgreSQL database, for
    # read-back/inspection.
    return {
        "engine": engine,
        "jobs": JobsBuffer(DATABASE_URL),
        "metadata_buffer": MetadataBuffer(DATABASE_URL),
        "chunks_buffer": ChunksBuffer(DATABASE_URL),
        "vector_buffer": VectorBuffer(DATABASE_URL),
        "vector_store": vector_store,
        "chunk_store": chunk_store,
    }


def test_pipeline_discovery_to_storage_then_cleanup(tmp_path, embedder, metadata_db, cleanup_jobs):
    docs = tmp_path / "corpus"
    docs.mkdir()
    _make_sample_files(docs)

    p = _build_pipeline(tmp_path, embedder, metadata_db)
    engine, jobs = p["engine"], p["jobs"]
    job_ids: list[str] = []

    try:
        _run_pipeline_assertions(p, engine, jobs, docs, job_ids, cleanup_jobs, metadata_db, embedder)
    finally:
        # Always release this test's vectors, even on assertion failure -- the
        # vectors table has no FK to chunks (see shared/postgres_init.py), so
        # a failed assertion here would otherwise leak real embeddings into
        # the shared table permanently: not just row-count noise, but an id
        # collision that corrupts later runs' own similarity-search
        # assertions (this is exactly how this test used to poison itself).
        owned = [vid for j in job_ids for vid in p["chunk_store"].get_vector_ids_by_job(j)]
        if owned:
            p["vector_store"].remove(np.array(owned, dtype=np.int64))


def _run_pipeline_assertions(p, engine, jobs, docs, job_ids, cleanup_jobs, metadata_db, embedder):
    # ── Run the real pipeline end to end (discovery + workers on real threads) ─
    final = engine.run_blocking(docs, recursive=True)
    assert final["enqueued"] == 3  # readme.txt + architecture.md + engine.pdf

    done = jobs.list_by_status(JobStatus.DONE.value)
    assert len(done) == 3
    job_ids.extend(j["job_id"] for j in done)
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

    # ── Real vectors: one per chunk, all in the shared pgvector table ──────
    total_chunks = sum(len(p["chunks_buffer"].get_by_job_id(j)) for j in job_ids)
    total_vectors = sum(len(p["vector_buffer"].get_by_job_id(j)) for j in job_ids)
    assert total_chunks > 0
    assert total_vectors == total_chunks
    # The vectors table is shared PostgreSQL (not a per-test on-disk index), so
    # check containment of THIS test's ids rather than the table's total size.
    owned_ids = [vid for j in job_ids for vid in p["chunk_store"].get_vector_ids_by_job(j)]
    assert len(owned_ids) == total_chunks
    assert all(vid in p["vector_store"] for vid in owned_ids)
    assert p["vector_store"].dimension == 384  # all-MiniLM-L6-v2

    # ── A real semantic query returns the most relevant document first ────
    query = "How does semantic search and the retrieval engine work?"
    qvec = np.array(
        embedder.embed([{"chunk_id": 0, "text": query}], "q")[0].vector,
        dtype=np.float32,
    )
    ids, scores = p["vector_store"].search(qvec, top_k=3)
    assert len(ids) == total_chunks
    assert float(scores[0]) > 0.3  # a genuine, meaningful similarity

    # Resolve the hit through the PERMANENT chunk store, not the transient
    # buffers: the vector id is a one-way hash, so this table is the only
    # route back to citable text.
    job_id_to_file = {j["job_id"]: Path(j["file_path"]).name for j in done}
    top_chunk = p["chunk_store"].get_by_vector_ids([int(ids[0])])[0]
    assert job_id_to_file[top_chunk.job_id] == "engine.pdf"  # retrieval-engine doc wins
    assert top_chunk.text  # the citable text itself came back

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

    # Permanent stores survive cleanup; the transient jobs rows are pruned once
    # past retention (the permanent record now lives in PostgreSQL).
    assert all(vid in p["vector_store"] for vid in owned_ids)
    for job_id in job_ids:
        assert metadata_db.get_by_job_id(job_id) is not None
    assert jobs.list_by_status(JobStatus.DONE.value) == []

    # ── The real guarantee: citation still works AFTER the buffers are gone ──
    # This is what the old buffer-based assertion could never prove.
    cited = p["chunk_store"].get_by_vector_ids([int(ids[0])])
    assert len(cited) == 1
    assert cited[0].text == top_chunk.text
    assert job_id_to_file[cited[0].job_id] == "engine.pdf"

    # And the chunk store knows exactly which vectors each job owns -- what
    # cleanup of superseded versions needs (no chunk-count guesswork).
    assert sum(len(p["chunk_store"].get_vector_ids_by_job(j)) for j in job_ids) == (
        total_chunks
    )
    for job_id in job_ids:
        owned = p["chunk_store"].get_vector_ids_by_job(job_id)
        assert owned == [chunk_vector_id(job_id, -1, i) for i in range(len(owned))]


def test_reindexing_same_folder_is_idempotent(tmp_path, embedder, metadata_db, cleanup_jobs):
    docs = tmp_path / "corpus"
    docs.mkdir()
    _make_sample_files(docs)

    p = _build_pipeline(tmp_path, embedder, metadata_db)
    engine = p["engine"]
    job_ids: list[str] = []

    try:
        assert engine.run_blocking(docs, recursive=True)["enqueued"] == 3
        job_ids.extend(j["job_id"] for j in p["jobs"].list_by_status(JobStatus.DONE.value))
        cleanup_jobs.extend(job_ids)
        # A second run over the same folder enqueues nothing new (dedup by path).
        assert engine.run_blocking(docs, recursive=True)["enqueued"] == 0
        # And nothing regressed: the three jobs are still DONE, none re-activated.
        assert len(p["jobs"].list_by_status(JobStatus.DONE.value)) == 3
    finally:
        # See test_pipeline_discovery_to_storage_then_cleanup's finally block:
        # this must run even on assertion failure or it leaks real embeddings
        # into the shared table permanently.
        owned = [vid for j in job_ids for vid in p["chunk_store"].get_vector_ids_by_job(j)]
        if owned:
            p["vector_store"].remove(np.array(owned, dtype=np.int64))


def test_extraction_failure_is_recorded_and_retried(tmp_path, embedder, metadata_db):
    docs = tmp_path / "bad"
    docs.mkdir()
    # A .pdf whose bytes are not a valid PDF -> the real extractor raises -> FAILED.
    (docs / "broken.pdf").write_bytes(b"this is not a real pdf file")

    p = _build_pipeline(tmp_path, embedder, metadata_db)
    engine, jobs = p["engine"], p["jobs"]
    job_id = None

    try:
        assert engine.run_blocking(docs, recursive=True)["enqueued"] == 1

        failed = jobs.list_by_status(JobStatus.FAILED.value)
        assert len(failed) == 1
        assert failed[0]["error_code"] is not None
        job_id = failed[0]["job_id"]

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
    finally:
        # Both the jobs buffer AND the permanent metadata table are shared
        # PostgreSQL now (not per-test isolated), so this job's rows must not
        # leak into the next test -- or into a real dev database, if this
        # suite is ever run against one instead of a scratch DB. Discovery
        # writes the metadata row (upsert_identity in discovery_producer.py)
        # before extraction runs at all, independent of whether it succeeds,
        # so a metadata row exists here even though this file always fails
        # extraction -- deleting only the jobs row (as this used to) left a
        # permanent "indexed" row behind forever. See the module-level
        # cleanup_jobs fixture's docstring for why both deletes are needed;
        # this test predates that fixture and used its own bespoke cleanup,
        # which is why it alone had this gap.
        if job_id is not None:
            metadata_db.delete_by_job_id(job_id)
            jobs.delete_by_job_id(job_id)
