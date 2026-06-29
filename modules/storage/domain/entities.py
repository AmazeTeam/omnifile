from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional


class FileStatus(str, Enum):
    PENDING = "pending"
    INDEXED = "indexed"
    FAILED = "failed"
    UPDATED = "updated"


@dataclass(slots=True)
class FileMetadata:
    """
    Represents a document stored in the metadata database.
    """

    id: Optional[int] = None

    path: str = ""
    name: str = ""
    extension: str = ""
    mime_type: str = ""

    size_bytes: int = 0

    file_hash: str = ""

    created_at: Optional[datetime] = None
    last_modified: Optional[datetime] = None
    indexed_at: Optional[datetime] = None

    status: FileStatus = FileStatus.PENDING


@dataclass(slots=True)
class Chunk:
    """
    Represents a text chunk extracted from a document.
    """

    id: Optional[int] = None

    file_id: int | None = None

    chunk_index: int = 0

    page_number: int = 0

    text: str = ""

    token_count: int = 0
    char_count: int = 0


@dataclass(slots=True)
class EmbeddingRecord:
    """
    Metadata describing a stored embedding.
    """

    id: Optional[int] = None

    chunk_id: int = 0

    vector_store_id: str = ""

    embedding_model: str = ""

    embedding_dimension: int = 0

    created_at: Optional[datetime] = None