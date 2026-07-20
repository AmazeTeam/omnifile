# REVIEW FIX (#6/#3): use stdlib dataclasses; drop shadowed datetime import & attrs dependency
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from enum import Enum


# REVIEW FIX (#18): shared job-status vocabulary matching the documented pipeline state machine
class JobStatus(str, Enum):
    QUEUED_EXTRACT = "queued_extract"
    EXTRACTING = "extracting"
    QUEUED_EMBED = "queued_embed"
    EMBEDDING = "embedding"
    QUEUED_STORE = "queued_store"
    STORING = "storing"
    DONE = "done"
    FAILED = "failed"


# REVIEW FIX (post-merge): consumers import BasicMetadata; a branch rename to FileMetadata broke them
@dataclass
class BasicMetadata:
    path: Path
    name: str | None
    extension: str | None
    size_bytes: int | None
    created_at: datetime | None
    last_modified: datetime | None


@dataclass
class ChunkData:
    job_id: str
    chunk_index: int
    text: str
    start_offset: int
    end_offset: int


@dataclass
class InferredMetadata:
    title: str | None
    author: str | None
    page_count: int | None
    language: str | None
    summary: str | None


# ── Permanent-store records ───────────────────────────────────────────────
# What the durable stores read back, as opposed to the in-flight shapes above.


@dataclass
class MetadataRecord:
    """A file's combined permanent metadata (one row per file)."""

    job_id: str
    basic: BasicMetadata
    inferred: InferredMetadata
    created_at: datetime
    updated_at: datetime


@dataclass
class ChunkRecord:
    """One permanently stored chunk, keyed by the FAISS vector id.

    ``vector_id`` is what a search returns; the rest is what a citation needs
    (the text itself plus where it came from inside the document).
    """

    vector_id: int
    job_id: str
    chunk_index: int
    text: str
    page_number: int | None = None
    section_title: str | None = None
    start_offset: int | None = None
    end_offset: int | None = None


# ── Embedding ─────────────────────────────────────────────────────────────


@dataclass
class EmbeddingResult:
    vector: list[float]
    job_id: str
    chunk_id: str
