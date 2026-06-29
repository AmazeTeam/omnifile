from __future__ import annotations

from modules.storage.domain.entities import (
    Chunk,
    EmbeddingRecord,
    FileMetadata,
    FileStatus,
)
from modules.storage.infrastructure.sqlite_model import (
    ChunkModel,
    EmbeddingModel,
    FileModel,
)


class FileMapper:
    """Bidirectional mapper between FileMetadata domain entity and FileModel ORM model."""

    @staticmethod
    def to_model(entity: FileMetadata) -> FileModel:
        return FileModel(
            id=entity.id,
            path=entity.path,
            name=entity.name,
            extension=entity.extension,
            mime_type=entity.mime_type,
            size_bytes=entity.size_bytes,
            file_hash=entity.file_hash,
            created_at=entity.created_at,
            last_modified=entity.last_modified,
            indexed_at=entity.indexed_at,
            status=entity.status,
        )

    @staticmethod
    def update_model(model: FileModel, entity: FileMetadata) -> None:
        """Apply entity values to an already-tracked ORM model in-place."""
        model.path = entity.path
        model.name = entity.name
        model.extension = entity.extension
        model.mime_type = entity.mime_type
        model.size_bytes = entity.size_bytes
        model.file_hash = entity.file_hash
        model.created_at = entity.created_at
        model.last_modified = entity.last_modified
        model.indexed_at = entity.indexed_at
        model.status = entity.status

    @staticmethod
    def to_entity(model: FileModel) -> FileMetadata:
        return FileMetadata(
            id=model.id,
            path=model.path,
            name=model.name,
            extension=model.extension,
            mime_type=model.mime_type,
            size_bytes=model.size_bytes,
            file_hash=model.file_hash,
            created_at=model.created_at,
            last_modified=model.last_modified,
            indexed_at=model.indexed_at,
            status=FileStatus(model.status),
        )


class ChunkMapper:
    """Bidirectional mapper between Chunk domain entity and ChunkModel ORM model."""

    @staticmethod
    def to_model(entity: Chunk) -> ChunkModel:
        return ChunkModel(
            id=entity.id,
            file_id=entity.file_id,
            chunk_index=entity.chunk_index,
            page_number=entity.page_number,
            text=entity.text,
            token_count=entity.token_count,
            char_count=entity.char_count,
        )

    @staticmethod
    def to_entity(model: ChunkModel) -> Chunk:
        return Chunk(
            id=model.id,
            file_id=model.file_id,
            chunk_index=model.chunk_index,
            page_number=model.page_number,
            text=model.text,
            token_count=model.token_count,
            char_count=model.char_count,
        )


class EmbeddingMapper:
    """Bidirectional mapper between EmbeddingRecord domain entity and EmbeddingModel ORM model."""

    @staticmethod
    def to_model(entity: EmbeddingRecord) -> EmbeddingModel:
        return EmbeddingModel(
            id=entity.id,
            chunk_id=entity.chunk_id,
            vector_store_id=entity.vector_store_id,
            embedding_model=entity.embedding_model,
            embedding_dimension=entity.embedding_dimension,
            created_at=entity.created_at,
        )

    @staticmethod
    def to_entity(model: EmbeddingModel) -> EmbeddingRecord:
        return EmbeddingRecord(
            id=model.id,
            chunk_id=model.chunk_id,
            vector_store_id=model.vector_store_id,
            embedding_model=model.embedding_model,
            embedding_dimension=model.embedding_dimension,
            created_at=model.created_at,
        )
