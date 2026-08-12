"""Regression test for a real bug: switching the embedding model via
/settings/embedding rebuilt the embedder and search_service, but never told
the already-running StorageWorker about the new vector store -- so it kept
writing through the OLD PgVectorStore instance, which still had the OLD
dimension cached even after the table's column was widened elsewhere. The
next file indexed after a model switch failed with InvalidEmbeddingError.

Fixed by StorageWorker.set_vector_store + TextIndexingEngine.update_vector_store
(mirroring the existing set_embedder/update_embedder pair). These tests cover
the fix at two levels:
  - the worker actually writes through whichever store it was last given
  - the engine actually reaches the running StorageWorker, not just a
    reference nobody reads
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
from omnifile.modules.shared.schemas import JobStatus
from omnifile.modules.storage.contracts.vector_store import IVectorStore
from omnifile.modules.text_indexing.application.engine import TextIndexingEngine
from omnifile.modules.text_indexing.application.stage_workers import (
    EmbeddingWorker,
    StorageWorker,
    chunk_vector_id,
)
from omnifile.modules.text_indexing.application.worker_orchestrator import WorkerOrchestrator

pytestmark = pytest.mark.skipif(
    not os.environ.get("METADATA_DATABASE_URL"),
    reason="METADATA_DATABASE_URL is not set; requires a running PostgreSQL instance",
)


class FakeVectorStore(IVectorStore):
    """Records exactly what was written to it -- the thing this bug needed
    to prove: writes after a swap land on the NEW instance, not the old one."""

    def __init__(self, dimension: int) -> None:
        self.dimension = dimension
        self.added: list[tuple[np.ndarray, np.ndarray]] = []

    def add(self, ids: np.ndarray, embeddings: np.ndarray) -> None:
        if embeddings.shape[1] != self.dimension:
            # Mirrors PgVectorStore._validate_embeddings's real behaviour --
            # this is what the bug actually threw in production.
            raise ValueError(
                f"Expected dimension {self.dimension}, received {embeddings.shape[1]}."
            )
        self.added.append((ids, embeddings))

    def search(self, query_embedding, top_k: int = 5):
        raise NotImplementedError

    def remove(self, ids: np.ndarray) -> None:
        pass

    def save(self) -> None:
        pass

    def load(self) -> None:
        pass


class InMemoryMetadataDB(MetadataDB):
    def __init__(self) -> None:
        self.basic: dict[str, object] = {}
        self.inferred: dict[str, object] = {}

    def upsert_basic(self, job_id, metadata) -> None:
        self.basic[job_id] = metadata

    def upsert_inferred(self, job_id, metadata) -> None:
        self.inferred[job_id] = metadata

    def exists(self, job_id: str) -> bool:
        return job_id in self.basic

    def get_by_job_id(self, job_id: str):
        return None

    def delete_by_job_id(self, job_id: str) -> bool:
        return self.basic.pop(job_id, None) is not None

    def list_job_ids_by_path_prefix(self, prefix: str) -> list[str]:
        return []


@pytest.fixture
def env(tmp_path):
    job_id = f"job-dim-{uuid.uuid4()}"
    db_url = os.environ["METADATA_DATABASE_URL"]
    jobs = JobsBuffer(db_url)
    metadata_buffer = MetadataBuffer(db_url)
    chunks_buffer = ChunksBuffer(db_url)
    vector_buffer = VectorBuffer(db_url)

    jobs.save({"job_id": job_id, "file_path": str(tmp_path / "doc.txt"),
               "status": JobStatus.QUEUED_STORE.value})
    metadata_buffer.save({"job_id": job_id, "path": str(tmp_path / "doc.txt"),
                          "name": "doc", "extension": "txt"})
    chunks_buffer.save({"job_id": job_id, "chunk_index": 0, "text": "one chunk",
                        "start_offset": 0, "end_offset": 9})
    # A vector shaped for the NEW model (8-dim), not the old one (4-dim) --
    # exactly what EmbeddingWorker would have written after a real model switch.
    vector_buffer.save({"job_id": job_id, "chunk_index": 0, "vector": [1.0] * 8})

    old_store = FakeVectorStore(dimension=4)
    from tests.unit.test_retrieval import InMemoryChunkStore

    worker = StorageWorker(jobs, metadata_buffer, chunks_buffer, vector_buffer,
                           InMemoryMetadataDB(), InMemoryChunkStore(), old_store,
                           WorkerConfig(metadata_database_url=db_url))
    yield {"worker": worker, "jobs": jobs, "old_store": old_store, "job_id": job_id}

    jobs.delete_by_job_id(job_id)  # cascades to the buffer tables


def test_without_the_fix_writing_a_new_dimension_through_the_old_store_fails(env):
    """Establishes the bug is real: the pre-fix state (never calling
    set_vector_store) genuinely raises on the very next indexed file."""
    assert env["worker"].run_once() is True
    assert env["jobs"].get_by_job_id(env["job_id"])[0]["status"] == JobStatus.FAILED.value
    assert env["old_store"].added == []


def test_set_vector_store_makes_the_worker_write_through_the_new_store(env):
    new_store = FakeVectorStore(dimension=8)
    env["worker"].set_vector_store(new_store)

    assert env["worker"].run_once() is True
    assert env["jobs"].get_by_job_id(env["job_id"])[0]["status"] == JobStatus.DONE.value
    assert len(new_store.added) == 1
    assert env["old_store"].added == []  # nothing leaked to the stale reference

    expected_id = chunk_vector_id(env["job_id"], -1, 0)
    written_ids, written_vectors = new_store.added[0]
    assert list(written_ids) == [expected_id]
    assert written_vectors.shape[1] == 8


# ── Engine-level plumbing: update_vector_store actually reaches the running
#    StorageWorker, the same way update_embedder already reaches EmbeddingWorker ──


def _bare_engine(storage_worker: StorageWorker, embedding_worker: EmbeddingWorker) -> TextIndexingEngine:
    orchestrator = WorkerOrchestrator(
        stages=[(storage_worker, 1), (embedding_worker, 1)],
        config=WorkerConfig(),
    )
    return TextIndexingEngine(
        producer=None, orchestrator=orchestrator, jobs=None, config=WorkerConfig(),
    )


def test_engine_update_vector_store_reaches_the_running_storage_worker(env):
    embedding_worker = EmbeddingWorker(None, None, None, None, WorkerConfig())
    engine = _bare_engine(env["worker"], embedding_worker)

    new_store = FakeVectorStore(dimension=8)
    engine.update_vector_store(new_store)

    assert env["worker"]._vector_store is new_store


def test_engine_update_embedder_and_update_vector_store_are_independent(env):
    """Calling one doesn't accidentally touch the other's collaborator --
    they were added together but are still two separate live-update seams."""
    embedding_worker = EmbeddingWorker(None, None, None, None, WorkerConfig())
    engine = _bare_engine(env["worker"], embedding_worker)

    sentinel_embedder = object()
    engine.update_embedder(sentinel_embedder)

    assert embedding_worker._embedder is sentinel_embedder
    assert env["worker"]._vector_store is env["old_store"]  # untouched
