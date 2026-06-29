import datetime
from pathlib import Path
from datetime import datetime
from attr import dataclass


@dataclass
class FileMetadata:
    path: Path
    name: str | None
    extension: str | None
    size_bytes: int | None
    created_at: datetime | None
    last_modified: datetime | None