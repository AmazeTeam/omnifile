"""PgVectorStore tests against a real PostgreSQL + pgvector instance.

Requires a running server: set METADATA_DATABASE_URL (same convention as
tests/unit/test_metadata_storage.py). Skipped otherwise. The table is shared
PostgreSQL rather than a per-test on-disk index, so every test uses its own
random id range and cleans up after itself.
"""
from __future__ import annotations

import os
import random

import numpy as np
import pytest

from omnifile.modules.storage.infrastructure.vectore_store_repo import PgVectorStore

pytestmark = pytest.mark.skipif(
    not os.environ.get("METADATA_DATABASE_URL"),
    reason="METADATA_DATABASE_URL is not set; requires a running PostgreSQL instance",
)

DIM = 384


@pytest.fixture
def sample_data():
    rng = np.random.default_rng(42)
    base = random.randint(1, 2**40)  # keep each test run's ids out of other tests' ranges
    ids = np.array([base + i for i in range(5)], dtype=np.int64)
    embeddings = rng.random((5, DIM)).astype(np.float32)
    return ids, embeddings


@pytest.fixture
def store():
    try:
        s = PgVectorStore(dimension=DIM, embedding_model="all-MiniLM-L6-v2")
    except Exception as exc:
        pytest.skip(f"PostgreSQL unavailable: {exc}")
    yield s


@pytest.fixture(autouse=True)
def cleanup(store: PgVectorStore, sample_data):
    ids, _ = sample_data
    yield
    store.remove(ids)


def test_add_vectors(store, sample_data):
    ids, embeddings = sample_data

    store.add(ids, embeddings)

    assert all(int(i) in store for i in ids)

def test_search(store, sample_data):
    ids, embeddings = sample_data

    store.add(ids, embeddings)

    found_ids, scores = store.search(
        query_embedding=embeddings[0],
        top_k=3,
    )

    assert len(found_ids) == 3
    assert len(scores) == 3
    assert found_ids[0] == ids[0]

def test_save_and_reload(sample_data):
    ids, embeddings = sample_data

    store = PgVectorStore(dimension=DIM, embedding_model="all-MiniLM-L6-v2")
    store.add(ids, embeddings)
    store.save()  # no-op: PostgreSQL already committed the rows

    # A fresh instance over the same database sees the same rows immediately.
    new_store = PgVectorStore(dimension=DIM, embedding_model="all-MiniLM-L6-v2")
    new_store.load()  # no-op

    found_ids, scores = new_store.search(
        query_embedding=embeddings[0],
        top_k=3,
    )

    assert len(found_ids) == 3
    assert len(scores) == 3
    assert found_ids[0] == ids[0]

    new_store.remove(ids)

def test_remove(store, sample_data):
    ids, embeddings = sample_data

    store.add(ids, embeddings)

    store.remove(np.array([ids[0]], dtype=np.int64))

    assert int(ids[0]) not in store
    assert all(int(i) in store for i in ids[1:])
