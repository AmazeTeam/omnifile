"""
Integration tests for stable file identity (job_id independent of content).

Covers the three things test_text_pipeline.py's existing idempotent-reindex
test doesn't: a REAL content edit re-using the same job_id (and leaving no
stale trailing chunks when the new content is shorter), a rename being
recognised as the same logical file rather than delete+reindex, and two
distinct files that happen to share content NOT being merged into one.

Same conventions as test_text_pipeline.py: real files, real discovery,
real embeddings, real PostgreSQL. Skipped without METADATA_DATABASE_URL.
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from omnifile.config.worker import WorkerConfig
from omnifile.modules.discoverer.domain.hashing import normalize_path
from omnifile.modules.text_indexing.application.factory import build_text_indexing_engine
from omnifile.modules.buffer.infrastructure.buffer import JobsBuffer
from omnifile.modules.shared.schemas import ImageAnalysis, JobStatus
from omnifile.modules.embedding.infrastructure.local_embedding import LocalEmbeddingService
from omnifile.modules.metadata_storage.infrastructure.postgres import PostgresMetadataDB
from omnifile.modules.metadata_storage.infrastructure.postgres_chunks import PostgresChunkStore

DATABASE_URL = os.environ.get("METADATA_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="METADATA_DATABASE_URL not set; set it to a running PostgreSQL to run this test",
)


@pytest.fixture(scope="module")
def embedder() -> LocalEmbeddingService:
    return LocalEmbeddingService(WorkerConfig().embedding_model_name)


@pytest.fixture
def metadata_db() -> PostgresMetadataDB:
    try:
        return PostgresMetadataDB(DATABASE_URL)
    except Exception as exc:  # pragma: no cover - env dependent
        pytest.skip(f"PostgreSQL unavailable: {exc}")


@pytest.fixture
def cleanup_jobs(metadata_db: PostgresMetadataDB):
    """Same pattern as test_text_pipeline.py: track and remove this test's
    rows afterwards, since the database is shared across the test session."""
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
    def analyze(self, image_path):
        return ImageAnalysis(caption="", text="", indexable=False)


def _build_pipeline(embedder: LocalEmbeddingService, metadata_db):
    from omnifile.modules.storage.infrastructure.vectore_store_repo import PgVectorStore

    config = WorkerConfig(metadata_database_url=DATABASE_URL, embed_batch_size=16)
    dim = len(embedder.embed([{"chunk_id": 0, "text": "probe"}], "probe")[0].vector)
    vector_store = PgVectorStore(dimension=dim, database_url=DATABASE_URL,
                                  embedding_model=config.embedding_model_name)
    chunk_store = PostgresChunkStore(DATABASE_URL)

    engine = build_text_indexing_engine(
        config, embedder=embedder, metadata_db=metadata_db,
        chunk_store=chunk_store, vector_store=vector_store,
        vision_client=_NoVisionClient(),
    )
    return {
        "engine": engine, "jobs": JobsBuffer(DATABASE_URL),
        "vector_store": vector_store, "chunk_store": chunk_store,
    }


def _all_vector_ids(p, job_ids: list[str]) -> list[int]:
    return [vid for j in job_ids for vid in p["chunk_store"].get_vector_ids_by_job(j)]


def test_content_edit_reuses_job_id_and_drops_stale_chunks(
    tmp_path, embedder, metadata_db, cleanup_jobs
):
    docs = tmp_path / "corpus"
    docs.mkdir()
    target = docs / "notes.txt"
    # Long enough to reliably produce more than one chunk (chunk_size=512),
    # so shrinking it below can actually lose trailing chunks if the fix
    # regresses -- a single-chunk file wouldn't exercise that path.
    target.write_text(("Paragraph about retrieval and indexing. " * 40), encoding="utf-8")

    p = _build_pipeline(embedder, metadata_db)
    engine, jobs = p["engine"], p["jobs"]
    job_ids: list[str] = []

    try:
        assert engine.run_blocking(docs, recursive=True)["enqueued"] == 1
        first_done = jobs.list_by_status(JobStatus.DONE.value)
        assert len(first_done) == 1
        job_id = first_done[0]["job_id"]
        job_ids.append(job_id)
        cleanup_jobs.append(job_id)

        original_chunk_count = len(p["chunk_store"].get_vector_ids_by_job(job_id))
        assert original_chunk_count > 1, "test needs a multi-chunk file to be meaningful"

        # Real content edit, much shorter -- fewer chunks than before.
        target.write_text("A single short sentence now.", encoding="utf-8")

        assert engine.run_blocking(docs, recursive=True)["enqueued"] == 1

        # SAME job_id: identity survived the edit (the bug this branch fixes).
        by_path = metadata_db.get_by_path(normalize_path(target.resolve()))
        assert by_path is not None
        assert by_path.job_id == job_id

        done_after = jobs.list_by_status(JobStatus.DONE.value)
        assert len(done_after) == 1  # not two rows for one path

        new_vector_ids = p["chunk_store"].get_vector_ids_by_job(job_id)
        assert len(new_vector_ids) < original_chunk_count
        # No stale trailing chunks: the store's own count for this job_id
        # matches the new content exactly, not old-count-plus-new.
        chunks = p["chunk_store"].get_by_vector_ids(new_vector_ids)
        assert all("single short sentence" in c.text for c in chunks)
    finally:
        owned = _all_vector_ids(p, job_ids)
        if owned:
            p["vector_store"].remove(np.array(owned, dtype=np.int64))


def test_rename_preserves_job_id_and_vectors(tmp_path, embedder, metadata_db, cleanup_jobs):
    docs = tmp_path / "corpus"
    docs.mkdir()
    original = docs / "draft.txt"
    original.write_text("A document about hybrid search and reranking.", encoding="utf-8")

    p = _build_pipeline(embedder, metadata_db)
    engine, jobs = p["engine"], p["jobs"]
    job_ids: list[str] = []

    try:
        assert engine.run_blocking(docs, recursive=True)["enqueued"] == 1
        done = jobs.list_by_status(JobStatus.DONE.value)
        job_id = done[0]["job_id"]
        job_ids.append(job_id)
        cleanup_jobs.append(job_id)
        original_vector_ids = set(p["chunk_store"].get_vector_ids_by_job(job_id))

        renamed = docs / "final.txt"
        original.rename(renamed)

        assert engine.run_blocking(docs, recursive=True)["enqueued"] == 0  # content unchanged

        record = metadata_db.get_by_job_id(job_id)
        assert record is not None
        assert Path(record.basic.path).name == "final.txt"

        # No new row was created for the new path.
        assert len(jobs.list_by_status(JobStatus.DONE.value)) == 1

        # Same vectors -- a rename must not force re-embedding.
        assert set(p["chunk_store"].get_vector_ids_by_job(job_id)) == original_vector_ids
    finally:
        owned = _all_vector_ids(p, job_ids)
        if owned:
            p["vector_store"].remove(np.array(owned, dtype=np.int64))


def test_pre_existing_row_is_recognized_not_duplicated(tmp_path, metadata_db, cleanup_jobs):
    """A row written under the OLD content-derived job_id scheme (no identity
    columns populated) must be found by MetadataDB.get_by_path after the
    schema migration runs -- not treated as a brand-new file.

    Without the backfill in PostgresMetadataDB._ensure_schema, get_by_path's
    `WHERE path_normalized = %s` can never match a NULL path_normalized (SQL:
    NULL = 'x' is never true), so the very first post-upgrade scan of a
    pre-existing file would mint it a fresh job_id and fully re-index it,
    leaving the old row orphaned -- exactly the duplication bug this whole
    feature exists to fix, just moved to trigger once at upgrade time. This
    doesn't go through DiscoveryProducer.seed(): it only needs to prove the
    lookup itself works post-migration, which is where the bug actually was.
    """
    import psycopg
    from datetime import datetime, timezone

    target = tmp_path / "legacy.txt"
    target.write_text("Content indexed before the identity fix.", encoding="utf-8")
    resolved = target.resolve()
    legacy_job_id = "legacy-content-hash-abc123"  # shape of a pre-V1 job_id
    now = datetime.now(timezone.utc)

    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        # Simulates a row from before path_normalized/content_hash existed --
        # written with only the columns the OLD schema had.
        conn.execute(
            "INSERT INTO metadata (job_id, path, name, extension, size_bytes, "
            "last_modified, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (legacy_job_id, str(resolved), "legacy", "txt", resolved.stat().st_size,
             datetime.fromtimestamp(resolved.stat().st_mtime, tz=timezone.utc), now, now),
        )
    cleanup_jobs.append(legacy_job_id)

    # Constructing a fresh PostgresMetadataDB re-runs _ensure_schema, which is
    # exactly what happens when the app starts up after this branch ships --
    # the backfill must run here, not only at table-creation time.
    migrated_db = PostgresMetadataDB(DATABASE_URL)

    found = migrated_db.get_by_path(normalize_path(resolved))
    assert found is not None, "legacy row not found by path after migration -- would duplicate"
    assert found.job_id == legacy_job_id


def test_identical_content_at_different_paths_is_not_merged(
    tmp_path, embedder, metadata_db, cleanup_jobs
):
    """Two distinct files sharing byte-identical content must stay two
    distinct index entries -- guards against the rename heuristic treating
    a legitimate duplicate as a move of the first into the second."""
    docs = tmp_path / "corpus"
    docs.mkdir()
    shared_text = "Shared boilerplate template text, unmodified in both copies."
    (docs / "copy_a.txt").write_text(shared_text, encoding="utf-8")
    (docs / "copy_b.txt").write_text(shared_text, encoding="utf-8")

    p = _build_pipeline(embedder, metadata_db)
    engine, jobs = p["engine"], p["jobs"]
    job_ids: list[str] = []

    try:
        assert engine.run_blocking(docs, recursive=True)["enqueued"] == 2
        done = jobs.list_by_status(JobStatus.DONE.value)
        assert len(done) == 2
        job_ids.extend(j["job_id"] for j in done)
        cleanup_jobs.extend(job_ids)

        names = {Path(j["file_path"]).name for j in done}
        assert names == {"copy_a.txt", "copy_b.txt"}
        assert len({j["job_id"] for j in done}) == 2  # distinct identities
    finally:
        owned = _all_vector_ids(p, job_ids)
        if owned:
            p["vector_store"].remove(np.array(owned, dtype=np.int64))
