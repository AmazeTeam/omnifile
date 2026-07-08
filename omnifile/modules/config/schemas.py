import datetime
from pathlib import Path
from datetime import datetime
from attr import dataclass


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
