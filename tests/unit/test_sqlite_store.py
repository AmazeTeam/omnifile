"""
Unit tests for SQLiteMetadataStore.

Uses an in-memory SQLite database — no files created on disk.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from modules.storage.domain.entities import (
    Chunk,
    EmbeddingRecord,
    FileMetadata,
    FileStatus,
)
from modules.storage.infrastructure.database import Base, build_engine
from modules.storage.infrastructure.sqlite_store import SQLiteMetadataStore


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="function")
def session():
    """
    Provide a fresh in-memory SQLite session for each test.
    Tables are created fresh and dropped after the test.
    """
    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    SessionFactory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    sess = SessionFactory()
    yield sess
    sess.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def store(session):
    return SQLiteMetadataStore(session)


def _make_file(**kwargs) -> FileMetadata:
    defaults = dict(
        path="/docs/test.pdf",
        name="test.pdf",
        extension=".pdf",
        mime_type="application/pdf",
        size_bytes=512,
        file_hash="hash_abc",
        created_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        last_modified=datetime(2024, 6, 1, tzinfo=timezone.utc),
        indexed_at=None,
        status=FileStatus.PENDING,
    )
    defaults.update(kwargs)
    return FileMetadata(**defaults)


def _make_chunk(file_id: int, index: int = 0) -> Chunk:
    return Chunk(
        file_id=file_id,
        chunk_index=index,
        page_number=1,
        text=f"Chunk text {index}",
        token_count=3,
        char_count=12,
    )


# ---------------------------------------------------------------------------
# save_file
# ---------------------------------------------------------------------------

class TestSaveFile:

    def test_returns_positive_integer_id(self, store, session):
        file_id = store.save_file(_make_file())
        session.commit()
        assert isinstance(file_id, int)
        assert file_id > 0

    def test_sequential_ids_are_different(self, store, session):
        id1 = store.save_file(_make_file(path="/a.pdf", file_hash="hash1"))
        id2 = store.save_file(_make_file(path="/b.pdf", file_hash="hash2"))
        session.commit()
        assert id1 != id2

    def test_does_not_commit_session(self, store, session):
        """Store must not commit — the UoW owns the transaction."""
        store.save_file(_make_file())
        # Rollback without committing; the file must disappear
        session.rollback()
        from modules.storage.infrastructure.sqlite_model import FileModel
        count = session.query(FileModel).count()
        assert count == 0


# ---------------------------------------------------------------------------
# save_chunks
# ---------------------------------------------------------------------------

class TestSaveChunks:

    def test_returns_list_of_integer_ids(self, store, session):
        file_id = store.save_file(_make_file())
        chunks = [_make_chunk(file_id, i) for i in range(3)]
        ids = store.save_chunks(chunks)
        session.commit()

        assert len(ids) == 3
        assert all(isinstance(i, int) and i > 0 for i in ids)

    def test_ids_are_unique(self, store, session):
        file_id = store.save_file(_make_file())
        chunks = [_make_chunk(file_id, i) for i in range(5)]
        ids = store.save_chunks(chunks)
        session.commit()
        assert len(set(ids)) == 5

    def test_empty_chunk_list_returns_empty(self, store, session):
        ids = store.save_chunks([])
        assert ids == []


# ---------------------------------------------------------------------------
# get_file / get_file_by_hash
# ---------------------------------------------------------------------------

class TestGetFile:

    def test_get_file_returns_entity(self, store, session):
        file_id = store.save_file(_make_file(path="/unique.pdf", file_hash="unique_hash"))
        session.commit()

        result = store.get_file(file_id)
        assert result is not None
        assert result.id == file_id
        assert result.path == "/unique.pdf"

    def test_get_file_returns_none_for_missing_id(self, store, session):
        result = store.get_file(99999)
        assert result is None

    def test_get_file_by_hash_returns_entity(self, store, session):
        store.save_file(_make_file(file_hash="specific_hash"))
        session.commit()

        result = store.get_file_by_hash("specific_hash")
        assert result is not None
        assert result.file_hash == "specific_hash"

    def test_get_file_by_hash_returns_none_for_missing(self, store, session):
        result = store.get_file_by_hash("nonexistent")
        assert result is None


# ---------------------------------------------------------------------------
# update_file
# ---------------------------------------------------------------------------

class TestUpdateFile:

    def test_update_file_changes_status(self, store, session):
        file_id = store.save_file(_make_file())
        session.commit()

        file = store.get_file(file_id)
        file.status = FileStatus.INDEXED
        store.update_file(file)
        session.commit()

        updated = store.get_file(file_id)
        assert updated.status == FileStatus.INDEXED

    def test_update_file_raises_for_missing_id(self, store, session):
        entity = _make_file()
        entity.id = 99999
        with pytest.raises(ValueError, match="not found"):
            store.update_file(entity)

    def test_update_file_raises_when_id_is_none(self, store, session):
        entity = _make_file()  # id=None by default
        with pytest.raises(ValueError, match="no id"):
            store.update_file(entity)


# ---------------------------------------------------------------------------
# delete_file
# ---------------------------------------------------------------------------

class TestDeleteFile:

    def test_delete_removes_file(self, store, session):
        file_id = store.save_file(_make_file())
        session.commit()

        store.delete_file(file_id)
        session.commit()

        assert store.get_file(file_id) is None

    def test_delete_nonexistent_file_is_silent(self, store, session):
        """Deleting a non-existent file should not raise."""
        store.delete_file(99999)  # must not raise
