"""Permanent chunk storage in PostgreSQL.

Requires a running server: set METADATA_DATABASE_URL (same convention as
tests/unit/test_metadata_storage.py). Skipped otherwise.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

from omnifile.modules.metadata_storage.infrastructure.postgres import PostgresMetadataDB
from omnifile.modules.metadata_storage.infrastructure.postgres_chunks import (
    PostgresChunkStore,
)
from omnifile.modules.shared.schemas import BasicMetadata, ChunkRecord

pytestmark = pytest.mark.skipif(
    not os.environ.get("METADATA_DATABASE_URL"),
    reason="METADATA_DATABASE_URL is not set; requires a running PostgreSQL instance",
)


@pytest.fixture
def db() -> PostgresMetadataDB:
    try:
        return PostgresMetadataDB()
    except Exception as exc:
        pytest.skip(f"PostgreSQL unavailable: {exc}")


@pytest.fixture
def store() -> PostgresChunkStore:
    try:
        return PostgresChunkStore()
    except Exception as exc:
        pytest.skip(f"PostgreSQL unavailable: {exc}")


@pytest.fixture
def job_id(db: PostgresMetadataDB, tmp_path: Path) -> str:
    # A chunk row references metadata(job_id), so the parent must exist first.
    job_id = f"test-{uuid.uuid4()}"
    db.upsert_basic(job_id, BasicMetadata(
        path=tmp_path / "doc.txt", name="doc", extension="txt", size_bytes=10,
        created_at=datetime.now(timezone.utc), last_modified=datetime.now(timezone.utc),
    ))
    yield job_id
    db.delete_by_job_id(job_id)


def _chunks(job_id: str, count: int = 3) -> list[ChunkRecord]:
    return [
        ChunkRecord(vector_id=abs(hash(f"{job_id}:{i}")) % (2**62), job_id=job_id,
                    chunk_index=i, text=f"Chunk number {i} of the document.",
                    start_offset=i * 50, end_offset=i * 50 + 30, page_number=i + 1)
        for i in range(count)
    ]


def test_save_and_resolve_by_vector_ids(store, job_id):
    chunks = _chunks(job_id)
    store.save_many(chunks)

    resolved = store.get_by_vector_ids([c.vector_id for c in chunks])
    assert len(resolved) == len(chunks)
    by_id = {c.vector_id: c for c in resolved}
    for original in chunks:
        stored = by_id[original.vector_id]
        assert stored.text == original.text
        assert stored.job_id == job_id
        assert stored.chunk_index == original.chunk_index
        assert stored.start_offset == original.start_offset
        assert stored.page_number == original.page_number


def test_save_many_is_idempotent(store, job_id):
    chunks = _chunks(job_id)
    store.save_many(chunks)
    store.save_many(chunks)

    assert len(store.get_by_vector_ids([c.vector_id for c in chunks])) == len(chunks)


def test_reindex_overwrites_text_for_the_same_vector_id(store, job_id):
    chunks = _chunks(job_id, count=1)
    store.save_many(chunks)

    chunks[0].text = "Rewritten after re-indexing."
    store.save_many(chunks)

    resolved = store.get_by_vector_ids([chunks[0].vector_id])
    assert resolved[0].text == "Rewritten after re-indexing."


def test_empty_inputs_are_no_ops(store):
    store.save_many([])
    assert store.get_by_vector_ids([]) == []


def test_unknown_vector_ids_are_omitted(store, job_id):
    store.save_many(_chunks(job_id, count=1))
    assert store.get_by_vector_ids([-999]) == []


def test_get_all_includes_stored_chunks(store, job_id):
    store.save_many(_chunks(job_id))
    stored = {c.vector_id for c in store.get_all() if c.job_id == job_id}
    assert len(stored) == 3


def test_get_vector_ids_by_job_returns_exact_ids(store, job_id):
    """What supersede/GC relies on: the exact ids a job owns."""
    chunks = _chunks(job_id)
    store.save_many(chunks)

    owned = store.get_vector_ids_by_job(job_id)
    assert sorted(owned) == sorted(c.vector_id for c in chunks)


def test_deleting_metadata_cascades_to_chunks(db, store, job_id):
    chunks = _chunks(job_id)
    store.save_many(chunks)

    db.delete_by_job_id(job_id)
    assert store.get_by_vector_ids([c.vector_id for c in chunks]) == []
