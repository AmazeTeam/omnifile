"""
Unit tests for UnitOfWork.

All infrastructure is mocked — no real SQLite or FAISS.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest

from modules.storage.application.dtos import IndexingResult
from modules.storage.application.unit_of_work import UnitOfWork
from modules.storage.domain.entities import (
    Chunk,
    FileMetadata,
    FileStatus,
)
from modules.storage.infrastructure.faiss_store import DuplicateVectorError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

DIM = 8


def _make_result(
    n_chunks: int = 3,
    file_hash: str = "abc123",
) -> IndexingResult:
    file = FileMetadata(
        path="/test/doc.pdf",
        name="doc.pdf",
        extension=".pdf",
        mime_type="application/pdf",
        size_bytes=1024,
        file_hash=file_hash,
        created_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        last_modified=datetime(2024, 6, 1, tzinfo=timezone.utc),
        status=FileStatus.PENDING,
    )
    chunks = [
        Chunk(file_id=None, chunk_index=i, page_number=1, text=f"text {i}", token_count=2, char_count=6)
        for i in range(n_chunks)
    ]
    rng = np.random.default_rng(0)
    embeddings = rng.random((n_chunks, DIM)).astype(np.float32)
    chunk_ids = np.arange(1, n_chunks + 1, dtype=np.int64)

    return IndexingResult(
        file=file,
        chunks=chunks,
        chunk_ids=chunk_ids,
        embeddings=embeddings,
        embedding_model="test-model",
        vector_dimension=DIM,
    )


def _make_uow(session=None, vector_store=None, store=None):
    """Build a UnitOfWork with fully mocked dependencies."""
    mock_session = session or MagicMock()
    mock_vector_store = vector_store or MagicMock()
    mock_store = store or MagicMock()

    # save_file returns a valid integer id
    mock_store.save_file.return_value = 42
    # save_chunks returns a list of IDs matching the chunk count
    mock_store.save_chunks.return_value = [10, 11, 12]

    def session_factory():
        return mock_session

    def store_factory(_session):
        return mock_store

    uow = UnitOfWork(
        session_factory=session_factory,
        vector_store=mock_vector_store,
        store_factory=store_factory,
    )
    return uow, mock_session, mock_vector_store, mock_store


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------

class TestCommitHappyPath:

    def test_returns_file_id(self):
        uow, _, _, _ = _make_uow()
        result = _make_result()
        file_id = uow.commit(result)
        assert file_id == 42

    def test_calls_save_file(self):
        uow, _, _, store = _make_uow()
        result = _make_result()
        uow.commit(result)
        store.save_file.assert_called_once()

    def test_calls_save_chunks_with_stamped_file_id(self):
        uow, _, _, store = _make_uow()
        result = _make_result()
        uow.commit(result)

        args = store.save_chunks.call_args[0][0]
        for chunk in args:
            assert chunk.file_id == 42

    def test_does_not_mutate_original_chunks(self):
        uow, _, _, _ = _make_uow()
        result = _make_result()
        original_ids = [c.file_id for c in result.chunks]
        uow.commit(result)
        after_ids = [c.file_id for c in result.chunks]
        # Original chunks must not have been mutated
        assert original_ids == after_ids

    def test_calls_save_embedding_records(self):
        uow, _, _, store = _make_uow()
        uow.commit(_make_result())
        store.save_embedding_records.assert_called_once()

    def test_commits_session(self):
        uow, session, _, _ = _make_uow()
        uow.commit(_make_result())
        session.commit.assert_called_once()

    def test_closes_session(self):
        uow, session, _, _ = _make_uow()
        uow.commit(_make_result())
        session.close.assert_called_once()

    def test_calls_vector_store_add_then_save(self):
        uow, _, vs, _ = _make_uow()
        uow.commit(_make_result())
        vs.add.assert_called_once()
        vs.save.assert_called_once()


# ---------------------------------------------------------------------------
# SQLite failure → rollback, no FAISS write
# ---------------------------------------------------------------------------

class TestSQLiteFailureRollback:

    def test_session_rolled_back_on_save_file_failure(self):
        mock_store = MagicMock()
        mock_store.save_file.side_effect = RuntimeError("DB error")
        uow, session, vs, _ = _make_uow(store=mock_store)

        with pytest.raises(RuntimeError):
            uow.commit(_make_result())

        session.rollback.assert_called_once()

    def test_session_closed_on_failure(self):
        mock_store = MagicMock()
        mock_store.save_file.side_effect = RuntimeError("DB error")
        uow, session, vs, _ = _make_uow(store=mock_store)

        with pytest.raises(RuntimeError):
            uow.commit(_make_result())

        session.close.assert_called_once()

    def test_faiss_add_not_called_on_sqlite_failure(self):
        mock_store = MagicMock()
        mock_store.save_file.side_effect = RuntimeError("DB error")
        uow, _, vs, _ = _make_uow(store=mock_store)

        with pytest.raises(RuntimeError):
            uow.commit(_make_result())

        vs.add.assert_not_called()
        vs.save.assert_not_called()


# ---------------------------------------------------------------------------
# FAISS failure → compensating remove
# ---------------------------------------------------------------------------

class TestFaissFailureCompensation:

    def test_compensating_remove_called_on_faiss_save_failure(self):
        mock_vs = MagicMock()
        mock_vs.save.side_effect = IOError("Disk full")
        uow, _, _, _ = _make_uow(vector_store=mock_vs)

        with pytest.raises(IOError):
            uow.commit(_make_result(n_chunks=3))

        mock_vs.remove.assert_called_once()
        removed_ids = mock_vs.remove.call_args[0][0]
        assert len(removed_ids) == 3

    def test_exception_is_reraised_after_compensation(self):
        mock_vs = MagicMock()
        mock_vs.save.side_effect = IOError("Disk full")
        uow, _, _, _ = _make_uow(vector_store=mock_vs)

        with pytest.raises(IOError):
            uow.commit(_make_result())

    def test_faiss_add_failure_triggers_compensation(self):
        mock_vs = MagicMock()
        mock_vs.add.side_effect = DuplicateVectorError("dupe")
        uow, _, _, _ = _make_uow(vector_store=mock_vs)

        with pytest.raises(DuplicateVectorError):
            uow.commit(_make_result(n_chunks=2))

        mock_vs.remove.assert_called_once()
