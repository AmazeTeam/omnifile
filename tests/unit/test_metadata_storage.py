import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

from omnifile.modules.config.schemas import BasicMetadata, InferredMetadata
from omnifile.modules.metadata_storage.infrastructure.postgres import PostgresMetadataDB

# No credentials in source. Set METADATA_DATABASE_URL to your own PostgreSQL
# instance to run these tests, e.g.
#   postgresql://USER:PASSWORD@localhost:5432/omnifile_test
# When it is unset the module is skipped so a plain `pytest` still passes.
pytestmark = pytest.mark.skipif(
    not os.environ.get("METADATA_DATABASE_URL"),
    reason="METADATA_DATABASE_URL is not set; requires a running PostgreSQL instance",
)


@pytest.fixture
def db() -> PostgresMetadataDB:
    try:
        return PostgresMetadataDB()
    except Exception as exc:
        pytest.skip(f"PostgreSQL unavailable: {exc}")


@pytest.fixture
def job_id() -> str:
    return f"test-{uuid.uuid4()}"


@pytest.fixture
def basic_metadata(tmp_path: Path) -> BasicMetadata:
    file_path = tmp_path / "report.pdf"
    file_path.write_text("content")
    stat = file_path.stat()
    return BasicMetadata(
        path=file_path,
        name="report",
        extension="pdf",
        size_bytes=stat.st_size,
        created_at=datetime.fromtimestamp(stat.st_ctime, tz=timezone.utc),
        last_modified=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
    )


@pytest.fixture
def inferred_metadata() -> InferredMetadata:
    return InferredMetadata(
        title="Annual Report",
        author="Jane Doe",
        page_count=42,
        language="en",
        summary="A summary of the annual report.",
    )


@pytest.fixture(autouse=True)
def cleanup(db: PostgresMetadataDB, job_id: str) -> None:
    db.delete_by_job_id(job_id)
    yield
    db.delete_by_job_id(job_id)


def test_get_by_job_id_returns_none_for_missing_job(db: PostgresMetadataDB, job_id: str) -> None:
    assert db.get_by_job_id(job_id) is None


def test_upsert_basic_creates_record(
    db: PostgresMetadataDB,
    job_id: str,
    basic_metadata: BasicMetadata,
) -> None:
    db.upsert_basic(job_id, basic_metadata)

    record = db.get_by_job_id(job_id)
    assert record is not None
    assert record.job_id == job_id
    assert record.basic.path == basic_metadata.path
    assert record.basic.name == basic_metadata.name
    assert record.basic.extension == basic_metadata.extension
    assert record.basic.size_bytes == basic_metadata.size_bytes
    assert record.inferred == InferredMetadata(
        title=None,
        author=None,
        page_count=None,
        language=None,
        summary=None,
    )


def test_upsert_basic_updates_existing_record(
    db: PostgresMetadataDB,
    job_id: str,
    basic_metadata: BasicMetadata,
) -> None:
    db.upsert_basic(job_id, basic_metadata)
    first = db.get_by_job_id(job_id)
    assert first is not None

    updated = BasicMetadata(
        path=basic_metadata.path,
        name="updated-name",
        extension=basic_metadata.extension,
        size_bytes=999,
        created_at=basic_metadata.created_at,
        last_modified=basic_metadata.last_modified,
    )
    db.upsert_basic(job_id, updated)

    record = db.get_by_job_id(job_id)
    assert record is not None
    assert record.basic.name == "updated-name"
    assert record.basic.size_bytes == 999
    assert record.created_at == first.created_at
    assert record.updated_at >= first.updated_at


def test_upsert_inferred_creates_partial_record(
    db: PostgresMetadataDB,
    job_id: str,
    inferred_metadata: InferredMetadata,
) -> None:
    db.upsert_inferred(job_id, inferred_metadata)

    record = db.get_by_job_id(job_id)
    assert record is not None
    assert record.inferred == inferred_metadata
    assert record.basic.name is None


def test_upsert_basic_then_inferred_combines_fields(
    db: PostgresMetadataDB,
    job_id: str,
    basic_metadata: BasicMetadata,
    inferred_metadata: InferredMetadata,
) -> None:
    db.upsert_basic(job_id, basic_metadata)
    db.upsert_inferred(job_id, inferred_metadata)

    record = db.get_by_job_id(job_id)
    assert record is not None
    assert record.basic.path == basic_metadata.path
    assert record.basic.name == basic_metadata.name
    assert record.inferred == inferred_metadata


def test_delete_by_job_id_removes_existing_record(
    db: PostgresMetadataDB,
    job_id: str,
    basic_metadata: BasicMetadata,
) -> None:
    db.upsert_basic(job_id, basic_metadata)

    assert db.delete_by_job_id(job_id) is True
    assert db.get_by_job_id(job_id) is None


def test_delete_by_job_id_returns_false_when_missing(db: PostgresMetadataDB, job_id: str) -> None:
    assert db.delete_by_job_id(job_id) is False
