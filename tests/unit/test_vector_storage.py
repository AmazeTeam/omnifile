from pathlib import Path

import numpy as np
import pytest

from omnifile.modules.storage.infrastructure.vectore_store_repo import FaissStore


@pytest.fixture
def sample_data():
    np.random.seed(42)

    ids = np.array([1, 2, 3, 4, 5], dtype=np.int64)
    embeddings = np.random.rand(5, 384).astype(np.float32)

    return ids, embeddings


@pytest.fixture
def store(tmp_path):
    return FaissStore(
        dimension=384,
        index_dir=tmp_path,
        embedding_model="all-MiniLM-L6-v2",
    )

def test_add_vectors(store, sample_data):
    ids, embeddings = sample_data

    store.add(ids, embeddings)

    assert len(store) == 5

def test_search(store, sample_data):
    ids, embeddings = sample_data

    store.add(ids, embeddings)

    found_ids, scores = store.search(
        query_embedding=embeddings[0],
        top_k=3,
    )

    assert len(found_ids) == 3
    assert len(scores) == 3
    assert found_ids[0] == 1

def test_save_and_reload(tmp_path, sample_data):
    ids, embeddings = sample_data

    store = FaissStore(
        dimension=384,
        index_dir=tmp_path,
        embedding_model="all-MiniLM-L6-v2",
    )

    store.add(ids, embeddings)
    store.save()

    new_store = FaissStore(
        dimension=384,
        index_dir=tmp_path,
        embedding_model="all-MiniLM-L6-v2",
    )

    assert len(new_store) == 5

    found_ids, scores = new_store.search(
        query_embedding=embeddings[0],
        top_k=3,
    )

    assert len(found_ids) == 3
    assert len(scores) == 3
    assert found_ids[0] == 1

def test_remove(store, sample_data):
    ids, embeddings = sample_data

    store.add(ids, embeddings)

    store.remove(np.array([1], dtype=np.int64))

    assert len(store) == 4