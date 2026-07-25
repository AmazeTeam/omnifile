"""StorageWorker persists chunk text permanently, with real buffers and pgvector.

Requires a running PostgreSQL + pgvector instance: set METADATA_DATABASE_URL
(same convention as tests/unit/test_metadata_storage.py). Skipped otherwise.
The only substitute is an in-memory ChunkStore (a real implementation of the
port, not a mock) plus a minimal in-memory MetadataDB.
"""
from __future__ import annotations

import os
import uuid

import numpy as np
import pytest

from omnifile.config.worker import WorkerConfig
from omnifile.modules.buffer.infrastructure.buffer import (
    ChunksBuffer,
    JobsBuffer,
    MetadataBuffer,
    VectorBuffer,
)
from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
from omnifile.modules.shared.schemas import JobStatus, MetadataRecord
from omnifile.modules.storage.infrastructure.vectore_store_repo import PgVectorStore
from omnifile.modules.text_indexing.application.stage_workers import (
    StorageWorker,
    chunk_vector_id,
)
from tests.unit.test_retrieval import InMemoryChunkStore

pytestmark = pytest.mark.skipif(
    not os.environ.get("METADATA_DATABASE_URL"),
    reason="METADATA_DATABASE_URL is not set; requires a running PostgreSQL instance",
)

# Matches the real embedding model's dimension (all-MiniLM-L6-v2) so this
# module can share the `vectors` table with every other pgvector-backed test
# without racing another file over the column's fixed width.
DIM = 384
CHUNK_TEXTS = ["First chunk about retrieval.", "Second chunk about storage."]


class InMemoryMetadataDB(MetadataDB):
    """Minimal real implementation of the MetadataDB port (file-level metadata)."""

    def __init__(self) -> None:
        self.basic: dict[str, object] = {}
        self.inferred: dict[str, object] = {}

    def upsert_basic(self, job_id, metadata) -> None:
        self.basic[job_id] = metadata

    def upsert_inferred(self, job_id, metadata) -> None:
        self.inferred[job_id] = metadata

    def exists(self, job_id: str) -> bool:
        return job_id in self.basic

    def get_by_job_id(self, job_id: str) -> MetadataRecord | None:
        return None

    def delete_by_job_id(self, job_id: str) -> bool:
        return self.basic.pop(job_id, None) is not None

    def list_job_ids_by_path_prefix(self, prefix: str) -> list[str]:
        return [job_id for job_id, meta in self.basic.items()
                if str(getattr(meta, "path", "")).startswith(prefix)]


@pytest.fixture
def env(tmp_path):
    job_id = f"job-storage-{uuid.uuid4()}"
    db_url = os.environ["METADATA_DATABASE_URL"]
    jobs = JobsBuffer(db_url)
    metadata_buffer = MetadataBuffer(db_url)
    chunks_buffer = ChunksBuffer(db_url)
    vector_buffer = VectorBuffer(db_url)

    jobs.save({"job_id": job_id, "file_path": str(tmp_path / "doc.txt"),
               "status": JobStatus.QUEUED_STORE.value})
    metadata_buffer.save({"job_id": job_id, "path": str(tmp_path / "doc.txt"),
                          "name": "doc", "extension": "txt"})

    for index, text in enumerate(CHUNK_TEXTS):
        chunks_buffer.save({"job_id": job_id, "chunk_index": index, "text": text,
                            "start_offset": index * 100, "end_offset": index * 100 + len(text),
                            "page_number": index + 1, "section_title": f"S{index}"})
        vector_buffer.save({"job_id": job_id, "chunk_index": index,
                            "vector": [float(index + 1)] * DIM})

    metadata_db = InMemoryMetadataDB()
    chunk_store = InMemoryChunkStore()
    vector_store = PgVectorStore(dimension=DIM, database_url=db_url)
    worker = StorageWorker(jobs, metadata_buffer, chunks_buffer, vector_buffer,
                           metadata_db, chunk_store, vector_store,
                           WorkerConfig(metadata_database_url=db_url))
    yield {"worker": worker, "jobs": jobs, "chunk_store": chunk_store,
           "vector_store": vector_store, "chunks_buffer": chunks_buffer,
           "job_id": job_id}

    owned = [chunk_vector_id(job_id, -1, i) for i in range(len(CHUNK_TEXTS))]
    vector_store.remove(np.array(owned, dtype=np.int64))
    jobs.delete_by_job_id(job_id)  # cascades to the buffer tables


def test_storage_worker_persists_chunks_and_completes_job(env):
    job_id = env["job_id"]
    assert env["worker"].run_once() is True
    assert env["jobs"].get_by_job_id(job_id)[0]["status"] == JobStatus.DONE.value

    stored = env["chunk_store"].get_all()
    assert [c.text for c in sorted(stored, key=lambda c: c.chunk_index)] == CHUNK_TEXTS


def test_stored_vector_ids_match_the_pgvector_ids(env):
    job_id = env["job_id"]
    env["worker"].run_once()

    expected = {chunk_vector_id(job_id, -1, i) for i in range(len(CHUNK_TEXTS))}
    assert {c.vector_id for c in env["chunk_store"].get_all()} == expected
    assert all(vector_id in env["vector_store"] for vector_id in expected)


def test_provenance_columns_are_carried_through(env):
    env["worker"].run_once()

    first = min(env["chunk_store"].get_all(), key=lambda c: c.chunk_index)
    assert first.start_offset == 0
    assert first.end_offset == len(CHUNK_TEXTS[0])
    assert first.page_number == 1
    assert first.section_title == "S0"


def test_chunks_survive_buffer_cleanup(env):
    """The whole point: buffers are transient, permanent chunk text is not."""
    job_id = env["job_id"]
    env["worker"].run_once()
    env["chunks_buffer"].delete_by_job_id(job_id)

    assert env["chunks_buffer"].get_by_job_id(job_id) == []
    assert len(env["chunk_store"].get_all()) == len(CHUNK_TEXTS)


def test_pgvector_search_resolves_to_stored_chunk_text(env):
    env["worker"].run_once()

    ids, _ = env["vector_store"].search(np.array([2.0] * DIM, dtype=np.float32), top_k=1)
    resolved = env["chunk_store"].get_by_vector_ids([int(ids[0])])
    assert len(resolved) == 1
    assert resolved[0].text in CHUNK_TEXTS


def test_reprocessing_the_same_job_is_idempotent(env):
    job_id = env["job_id"]
    env["worker"].run_once()
    env["jobs"].update_status(job_id, JobStatus.QUEUED_STORE.value)
    env["worker"].run_once()

    assert len(env["chunk_store"].get_all()) == len(CHUNK_TEXTS)
    owned = [chunk_vector_id(job_id, -1, i) for i in range(len(CHUNK_TEXTS))]
    assert all(vid in env["vector_store"] for vid in owned)


def test_vector_ids_by_job_are_exact_and_ordered(env):
    """What supersede/GC will rely on: the exact ids a job owns, no guesswork."""
    job_id = env["job_id"]
    env["worker"].run_once()

    owned = env["chunk_store"].get_vector_ids_by_job(job_id)
    assert owned == sorted(chunk_vector_id(job_id, -1, i) for i in range(len(CHUNK_TEXTS)))
