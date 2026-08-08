from datetime import datetime
from pathlib import Path

from omnifile.modules.shared.schemas import BasicMetadata, InferredMetadata
from omnifile.modules.shared.schemas import MetadataRecord


def basic_to_columns(metadata: BasicMetadata) -> dict:
    return {
        "path": str(metadata.path),
        "name": metadata.name,
        "extension": metadata.extension,
        "size_bytes": metadata.size_bytes,
        "created_at_file": metadata.created_at,
        "last_modified": metadata.last_modified,
    }


def inferred_to_columns(metadata: InferredMetadata) -> dict:
    return {
        "title": metadata.title,
        "author": metadata.author,
        "page_count": metadata.page_count,
        "language": metadata.language,
        "summary": metadata.summary,
    }


def row_to_record(job_id: str, row: dict) -> MetadataRecord:
    path_value = row.get("path")
    basic = BasicMetadata(
        path=Path(path_value) if path_value else Path("."),
        name=row.get("name"),
        extension=row.get("extension"),
        size_bytes=row.get("size_bytes"),
        created_at=row.get("created_at_file"),
        last_modified=row.get("last_modified"),
    )
    inferred = InferredMetadata(
        title=row.get("title"),
        author=row.get("author"),
        page_count=row.get("page_count"),
        language=row.get("language"),
        summary=row.get("summary"),
    )
    return MetadataRecord(
        job_id=job_id,
        basic=basic,
        inferred=inferred,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        path_normalized=row.get("path_normalized"),
        content_hash=row.get("content_hash"),
        extracted_text_hash=row.get("extracted_text_hash"),
    )


def empty_row(created_at: datetime, updated_at: datetime) -> dict:
    return {
        "path": None,
        "name": None,
        "extension": None,
        "size_bytes": None,
        "created_at_file": None,
        "last_modified": None,
        "title": None,
        "author": None,
        "page_count": None,
        "language": None,
        "summary": None,
        "created_at": created_at,
        "updated_at": updated_at,
    }
