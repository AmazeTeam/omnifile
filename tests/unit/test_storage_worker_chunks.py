"""StorageWorker persists chunk text permanently, with real buffers and FAISS.

Runs without PostgreSQL by using the in-memory ChunkStore from test_retrieval
plus a minimal in-memory MetadataDB (real implementations of the ports, not mocks).
"""
from __future__ import annotations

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
from omnifile.modules.storage.infrastructure.vectore_store_repo import FaissStore
from omnifile.modules.text_indexing.application.stage_workers import (
    StorageWorker,
    chunk_vector_id,
)
from tests.unit.test_retrieval import InMemoryChunkStore

DIM = 4
JOB_ID = "job-storage-1"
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


@pytest.fixture
def env(tmp_path):
    db_path = str(tmp_path / "buffers.db")
    jobs = JobsBuffer(db_path)
    metadata_buffer = MetadataBuffer(db_path)
    chunks_buffer = ChunksBuffer(db_path)
    vector_buffer = VectorBuffer(db_path)

    jobs.save({"job_id": JOB_ID, "file_path": str(tmp_path / "doc.txt"),
               "status": JobStatus.QUEUED_STORE.value})
    metadata_buffer.save({"job_id": JOB_ID, "path": str(tmp_path / "doc.txt"),
                          "name": "doc", "extension": "txt"})

    for index, text in enumerate(CHUNK_TEXTS):
        chunks_buffer.save({"job_id": JOB_ID, "chunk_index": index, "text": text,
                            "start_offset": index * 100, "end_offset": index * 100 + len(text),
                            "page_number": index + 1, "section_title": f"S{index}"})
        vector_buffer.save({"job_id": JOB_ID, "chunk_index": index,
                            "vector": [float(index + 1)] * DIM})

    metadata_db = InMemoryMetadataDB()
    chunk_store = InMemoryChunkStore()
    vector_store = FaissStore(dimension=DIM, index_dir=str(tmp_path / "faiss"))
    worker = StorageWorker(jobs, metadata_buffer, chunks_buffer, vector_buffer,
                           metadata_db, chunk_store, vector_store,
                           WorkerConfig(buffers_db_path=db_path))
    return {"worker": worker, "jobs": jobs, "chunk_store": chunk_store,
            "vector_store": vector_store, "chunks_buffer": chunks_buffer}


def test_storage_worker_persists_chunks_and_completes_job(env):
    assert env["worker"].run_once() is True
    assert env["jobs"].get_by_job_id(JOB_ID)[0]["status"] == JobStatus.DONE.value

    stored = env["chunk_store"].get_all()
    assert [c.text for c in sorted(stored, key=lambda c: c.chunk_index)] == CHUNK_TEXTS


def test_stored_vector_ids_match_the_faiss_ids(env):
    env["worker"].run_once()

    expected = {chunk_vector_id(JOB_ID, i) for i in range(len(CHUNK_TEXTS))}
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
    env["worker"].run_once()
    env["chunks_buffer"].delete_by_job_id(JOB_ID)

    assert env["chunks_buffer"].get_by_job_id(JOB_ID) == []
    assert len(env["chunk_store"].get_all()) == len(CHUNK_TEXTS)


def test_faiss_search_resolves_to_stored_chunk_text(env):
    env["worker"].run_once()

    ids, _ = env["vector_store"].search(np.array([2.0] * DIM, dtype=np.float32), top_k=1)
    resolved = env["chunk_store"].get_by_vector_ids([int(ids[0])])
    assert len(resolved) == 1
    assert resolved[0].text in CHUNK_TEXTS


def test_reprocessing_the_same_job_is_idempotent(env):
    env["worker"].run_once()
    env["jobs"].update_status(JOB_ID, JobStatus.QUEUED_STORE.value)
    env["worker"].run_once()

    assert len(env["chunk_store"].get_all()) == len(CHUNK_TEXTS)
    assert env["vector_store"].size == len(CHUNK_TEXTS)


def test_vector_ids_by_job_are_exact_and_ordered(env):
    """What supersede/GC will rely on: the exact ids a job owns, no guesswork."""
    env["worker"].run_once()

    owned = env["chunk_store"].get_vector_ids_by_job(JOB_ID)
    assert owned == sorted(chunk_vector_id(JOB_ID, i) for i in range(len(CHUNK_TEXTS)))
