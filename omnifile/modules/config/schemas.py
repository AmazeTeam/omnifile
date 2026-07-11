# REVIEW FIX (#6/#3): use stdlib dataclasses; drop shadowed datetime import & attrs dependency
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass
class FileMetadata:
    path: Path
    name: str | None
    extension: str | None
    size_bytes: int | None
    created_at: datetime | None
    last_modified: datetime | None
