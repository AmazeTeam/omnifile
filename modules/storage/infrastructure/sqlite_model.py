from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)

from sqlalchemy.orm import (
    Mapped,
    mapped_column,
    relationship,
)

from modules.storage.domain.entities import FileStatus
from .database import Base


class FileModel(Base):
    __tablename__ = "files"

    __table_args__ = (
        # path already has unique=True on the column — no redundant index needed.
        # file_hash uniqueness is enforced here to prevent duplicate indexing
        # from concurrent workers.
        UniqueConstraint("file_hash", name="uq_file_hash"),
        Index("idx_file_hash", "file_hash"),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    path: Mapped[str] = mapped_column(
        String(1024),
        nullable=False,
        unique=True,
    )

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    extension: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    mime_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    size_bytes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    file_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
    )

    last_modified: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
    )

    indexed_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )

    status: Mapped[FileStatus] = mapped_column(
        Enum(FileStatus),
        nullable=False,
        default=FileStatus.PENDING,
    )

    # lazy="select" (the SQLAlchemy default) — loads only when explicitly
    # accessed. "selectin" was loading all chunks on every file query,
    # which is catastrophic for files with thousands of chunks.
    chunks: Mapped[list["ChunkModel"]] = relationship(
        back_populates="file",
        cascade="all, delete-orphan",
        lazy="select",
    )


class ChunkModel(Base):
    __tablename__ = "chunks"

    __table_args__ = (
        UniqueConstraint(
            "file_id",
            "chunk_index",
            name="uq_file_chunk",
        ),
        Index("idx_chunk_file", "file_id"),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    file_id: Mapped[int] = mapped_column(
        ForeignKey(
            "files.id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    chunk_index: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    page_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    text: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    token_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    char_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    file: Mapped["FileModel"] = relationship(
        back_populates="chunks",
        lazy="select",
    )

    embedding: Mapped["EmbeddingModel"] = relationship(
        back_populates="chunk",
        cascade="all, delete-orphan",
        uselist=False,
        lazy="select",
    )


class EmbeddingModel(Base):
    __tablename__ = "embeddings"

    __table_args__ = (
        Index("idx_chunk_embedding", "chunk_id"),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    chunk_id: Mapped[int] = mapped_column(
        ForeignKey(
            "chunks.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        unique=True,
    )

    # FAISS integer IDs are stored as BigInteger for type correctness.
    # Using String previously forced unnecessary string↔int conversions.
    vector_store_id: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        unique=True,
    )

    embedding_model: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    embedding_dimension: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    # Python-side default avoids SQLite server_default returning a raw
    # string instead of a datetime object, which breaks ORM mapping.
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    chunk: Mapped["ChunkModel"] = relationship(
        back_populates="embedding",
        lazy="select",
    )