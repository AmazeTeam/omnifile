"""
Unit tests for FileMapper, ChunkMapper, EmbeddingMapper.

All tests are pure in-memory — no database, no FAISS.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from modules.storage.domain.entities import (
    Chunk,
    EmbeddingRecord,
    FileMetadata,
    FileStatus,
)
from modules.storage.infrastructure.mappers import (
    ChunkMapper,
    EmbeddingMapper,
    FileMapper,
)
from modules.storage.infrastructure.sqlite_model import (
    ChunkModel,
    EmbeddingModel,
    FileModel,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _file_entity(**kwargs) -> FileMetadata:
    defaults = dict(
        id=None,
        path="/docs/report.pdf",
        name="report.pdf",
        extension=".pdf",
        mime_type="application/pdf",
        size_bytes=1024,
        file_hash="abc123",
        created_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        last_modified=datetime(2024, 6, 1, tzinfo=timezone.utc),
        indexed_at=None,
        status=FileStatus.PENDING,
    )
    defaults.update(kwargs)
    return FileMetadata(**defaults)


def _chunk_entity(**kwargs) -> Chunk:
    defaults = dict(
        id=None,
        file_id=1,
        chunk_index=0,
        page_number=1,
        text="Hello world",
        token_count=2,
        char_count=11,
    )
    defaults.update(kwargs)
    return Chunk(**defaults)


def _embedding_entity(**kwargs) -> EmbeddingRecord:
    defaults = dict(
        id=None,
        chunk_id=1,
        vector_store_id="42",
        embedding_model="text-embedding-3-small",
        embedding_dimension=384,
        created_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
    )
    defaults.update(kwargs)
    return EmbeddingRecord(**defaults)


# ---------------------------------------------------------------------------
# FileMapper
# ---------------------------------------------------------------------------

class TestFileMapper:

    def test_to_model_round_trips_all_fields(self):
        entity = _file_entity()
        model = FileMapper.to_model(entity)

        assert model.path == entity.path
        assert model.name == entity.name
        assert model.extension == entity.extension
        assert model.mime_type == entity.mime_type
        assert model.size_bytes == entity.size_bytes
        assert model.file_hash == entity.file_hash
        assert model.created_at == entity.created_at
        assert model.last_modified == entity.last_modified
        assert model.indexed_at == entity.indexed_at
        assert model.status == entity.status

    def test_to_entity_round_trips_all_fields(self):
        model = FileModel(
            id=99,
            path="/docs/report.pdf",
            name="report.pdf",
            extension=".pdf",
            mime_type="application/pdf",
            size_bytes=2048,
            file_hash="deadbeef",
            created_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
            last_modified=datetime(2024, 6, 1, tzinfo=timezone.utc),
            indexed_at=None,
            status=FileStatus.INDEXED,
        )
        entity = FileMapper.to_entity(model)

        assert entity.id == 99
        assert entity.path == model.path
        assert entity.status == FileStatus.INDEXED

    def test_update_model_mutates_all_fields(self):
        model = FileModel(
            id=1,
            path="/old/path.txt",
            name="path.txt",
            extension=".txt",
            mime_type="text/plain",
            size_bytes=100,
            file_hash="old_hash",
            created_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
            last_modified=datetime(2020, 1, 1, tzinfo=timezone.utc),
            indexed_at=None,
            status=FileStatus.PENDING,
        )
        updated_entity = _file_entity(
            id=1,
            path="/new/path.txt",
            file_hash="new_hash",
            status=FileStatus.INDEXED,
        )
        FileMapper.update_model(model, updated_entity)

        assert model.path == "/new/path.txt"
        assert model.file_hash == "new_hash"
        assert model.status == FileStatus.INDEXED


# ---------------------------------------------------------------------------
# ChunkMapper
# ---------------------------------------------------------------------------

class TestChunkMapper:

    def test_to_model_round_trips_all_fields(self):
        entity = _chunk_entity()
        model = ChunkMapper.to_model(entity)

        assert model.file_id == entity.file_id
        assert model.chunk_index == entity.chunk_index
        assert model.page_number == entity.page_number
        assert model.text == entity.text
        assert model.token_count == entity.token_count
        assert model.char_count == entity.char_count

    def test_to_entity_round_trips_all_fields(self):
        model = ChunkModel(
            id=7,
            file_id=3,
            chunk_index=2,
            page_number=5,
            text="Some text content",
            token_count=3,
            char_count=17,
        )
        entity = ChunkMapper.to_entity(model)

        assert entity.id == 7
        assert entity.file_id == 3
        assert entity.text == "Some text content"


# ---------------------------------------------------------------------------
# EmbeddingMapper
# ---------------------------------------------------------------------------

class TestEmbeddingMapper:

    def test_to_model_round_trips_all_fields(self):
        entity = _embedding_entity()
        model = EmbeddingMapper.to_model(entity)

        assert model.chunk_id == entity.chunk_id
        assert model.vector_store_id == entity.vector_store_id
        assert model.embedding_model == entity.embedding_model
        assert model.embedding_dimension == entity.embedding_dimension

    def test_to_entity_round_trips_all_fields(self):
        model = EmbeddingModel(
            id=5,
            chunk_id=10,
            vector_store_id="99",
            embedding_model="text-embedding-3-small",
            embedding_dimension=384,
            created_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        )
        entity = EmbeddingMapper.to_entity(model)

        assert entity.id == 5
        assert entity.chunk_id == 10
        assert entity.vector_store_id == "99"
