"""
Unit tests for FaissStore.

No real FAISS index files are written to the project — all tests use a
temporary directory that is cleaned up after each test.
"""

from __future__ import annotations

import numpy as np
import pytest

from modules.storage.infrastructure.faiss_store import (
    DimensionMismatchError,
    DuplicateVectorError,
    EmptyIndexError,
    FaissStore,
    InvalidEmbeddingError,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

DIM = 8  # small dimension for fast tests


@pytest.fixture
def store(tmp_path):
    return FaissStore(dimension=DIM, index_dir=tmp_path, embedding_model="test-model")


def _rand_embeddings(n: int, dim: int = DIM) -> np.ndarray:
    rng = np.random.default_rng(42)
    return rng.random((n, dim)).astype(np.float32)


def _ids(start: int, count: int) -> np.ndarray:
    return np.arange(start, start + count, dtype=np.int64)


# ---------------------------------------------------------------------------
# Initialization
# ---------------------------------------------------------------------------

class TestInit:

    def test_dimension_must_be_positive(self, tmp_path):
        with pytest.raises(ValueError, match="positive"):
            FaissStore(dimension=0, index_dir=tmp_path)

    def test_new_store_is_empty(self, store):
        assert store.is_empty()
        assert len(store) == 0

    def test_index_dir_created(self, tmp_path):
        sub = tmp_path / "nested" / "dir"
        FaissStore(dimension=DIM, index_dir=sub)
        assert sub.exists()


# ---------------------------------------------------------------------------
# add()
# ---------------------------------------------------------------------------

class TestAdd:

    def test_add_increases_size(self, store):
        store.add(_ids(1, 5), _rand_embeddings(5))
        assert len(store) == 5

    def test_add_multiple_batches(self, store):
        store.add(_ids(1, 3), _rand_embeddings(3))
        store.add(_ids(4, 3), _rand_embeddings(3))
        assert len(store) == 6

    def test_add_raises_on_duplicate_ids(self, store):
        store.add(_ids(1, 3), _rand_embeddings(3))
        with pytest.raises(DuplicateVectorError):
            store.add(_ids(2, 2), _rand_embeddings(2))  # IDs 2,3 already exist

    def test_add_raises_on_wrong_dimension(self, store):
        bad = np.random.rand(3, DIM + 1).astype(np.float32)
        with pytest.raises(InvalidEmbeddingError, match="dimension"):
            store.add(_ids(1, 3), bad)

    def test_add_raises_on_id_count_mismatch(self, store):
        with pytest.raises(InvalidEmbeddingError, match="equal"):
            store.add(_ids(1, 5), _rand_embeddings(3))

    def test_add_raises_on_non_ndarray_embeddings(self, store):
        with pytest.raises(InvalidEmbeddingError):
            store.add(_ids(1, 2), [[0.1] * DIM, [0.2] * DIM])

    def test_add_normalises_embeddings(self, store):
        """After add, vectors stored in FAISS should be L2-normalised."""
        embeddings = _rand_embeddings(1)
        store.add(_ids(1, 1), embeddings)
        reconstructed = store._index.reconstruct(1)
        norm = np.linalg.norm(reconstructed)
        assert abs(norm - 1.0) < 1e-5


# ---------------------------------------------------------------------------
# search()
# ---------------------------------------------------------------------------

class TestSearch:

    def test_search_raises_on_empty_index(self, store):
        query = _rand_embeddings(1)[0]
        with pytest.raises(EmptyIndexError):
            store.search(query)

    def test_search_returns_correct_shapes(self, store):
        store.add(_ids(1, 10), _rand_embeddings(10))
        ids, scores = store.search(_rand_embeddings(1)[0], top_k=5)
        assert ids.shape == (5,)
        assert scores.shape == (5,)

    def test_search_clamps_top_k_to_index_size(self, store):
        store.add(_ids(1, 3), _rand_embeddings(3))
        ids, scores = store.search(_rand_embeddings(1)[0], top_k=100)
        # Should return at most 3 results, not 100
        assert len(ids) <= 3

    def test_search_no_sentinel_ids(self, store):
        store.add(_ids(1, 5), _rand_embeddings(5))
        ids, _ = store.search(_rand_embeddings(1)[0], top_k=10)
        assert -1 not in ids

    def test_search_scores_are_in_valid_range(self, store):
        store.add(_ids(1, 10), _rand_embeddings(10))
        _, scores = store.search(_rand_embeddings(1)[0], top_k=5)
        assert np.all(scores >= -1.0 - 1e-5)
        assert np.all(scores <= 1.0 + 1e-5)

    def test_search_top_k_zero_raises(self, store):
        store.add(_ids(1, 5), _rand_embeddings(5))
        with pytest.raises(ValueError, match="top_k"):
            store.search(_rand_embeddings(1)[0], top_k=0)

    def test_search_wrong_dimension_raises(self, store):
        store.add(_ids(1, 5), _rand_embeddings(5))
        bad_query = np.random.rand(DIM + 5).astype(np.float32)
        with pytest.raises(InvalidEmbeddingError, match="dimension"):
            store.search(bad_query)

    def test_search_accepts_1d_query(self, store):
        store.add(_ids(1, 5), _rand_embeddings(5))
        query_1d = _rand_embeddings(1)[0]  # shape (DIM,)
        ids, scores = store.search(query_1d, top_k=3)
        assert len(ids) <= 3


# ---------------------------------------------------------------------------
# remove()
# ---------------------------------------------------------------------------

class TestRemove:

    def test_remove_decreases_size(self, store):
        store.add(_ids(1, 5), _rand_embeddings(5))
        store.remove(np.array([1, 2], dtype=np.int64))
        assert len(store) == 3

    def test_removed_id_not_in_store(self, store):
        store.add(_ids(10, 3), _rand_embeddings(3))
        store.remove(np.array([10], dtype=np.int64))
        assert 10 not in store

    def test_present_id_in_store(self, store):
        store.add(_ids(10, 3), _rand_embeddings(3))
        assert 10 in store
        assert 12 in store
        assert 13 not in store  # was never added


# ---------------------------------------------------------------------------
# save() / load()
# ---------------------------------------------------------------------------

class TestPersistence:

    def test_save_creates_index_file(self, store, tmp_path):
        store.add(_ids(1, 5), _rand_embeddings(5))
        store.save()
        assert (tmp_path / "index.faiss").exists()
        assert (tmp_path / "metadata.json").exists()

    def test_load_restores_vector_count(self, store, tmp_path):
        store.add(_ids(1, 7), _rand_embeddings(7))
        store.save()

        store2 = FaissStore(dimension=DIM, index_dir=tmp_path)
        assert len(store2) == 7

    def test_load_raises_on_dimension_mismatch(self, tmp_path):
        s1 = FaissStore(dimension=DIM, index_dir=tmp_path)
        s1.add(_ids(1, 3), _rand_embeddings(3))
        s1.save()

        with pytest.raises(DimensionMismatchError):
            FaissStore(dimension=DIM + 4, index_dir=tmp_path)

    def test_created_at_is_stable_across_saves(self, store, tmp_path):
        store.add(_ids(1, 2), _rand_embeddings(2))
        store.save()
        first_created_at = store._created_at

        store.add(_ids(3, 2), _rand_embeddings(2))
        store.save()

        assert store._created_at == first_created_at


# ---------------------------------------------------------------------------
# clear()
# ---------------------------------------------------------------------------

class TestClear:

    def test_clear_resets_to_empty(self, store):
        store.add(_ids(1, 5), _rand_embeddings(5))
        store.clear()
        assert store.is_empty()


# ---------------------------------------------------------------------------
# health_check()
# ---------------------------------------------------------------------------

class TestHealthCheck:

    def test_health_check_returns_healthy(self, store):
        result = store.health_check()
        assert result["status"] == "healthy"
        assert "vectors" in result
        assert "dimension" in result
