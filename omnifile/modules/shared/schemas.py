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
