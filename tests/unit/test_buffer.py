from __future__ import annotations

from pathlib import Path

import pytest

from omnifile.modules.buffer.contracts.buffer import IBuffer
from omnifile.modules.buffer.infrastructure.buffer import (
    ChunksBuffer,
    JobsBuffer,
    MetadataBuffer,
    VectorBuffer,
)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "buffers.sqlite3"


def test_buffer_base_class_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        IBuffer()


def test_jobs_buffer_saves_claims_updates_and_deletes(db_path: Path) -> None:
    buffer = JobsBuffer(str(db_path))

    buffer.save({"job_id": "job-1", "file_path": "/files/report.pdf"})
    buffer.save({"job_id": "job-2", "file_path": "/files/notes.txt", "status": "processing"})

    assert buffer.exists("/files/report.pdf") is True
    assert buffer.get_by_job_id("job-1")[0]["status"] == "discovered"

    claimed = buffer.claim_next("discovered", "processing")
    assert claimed is not None
    assert claimed["job_id"] == "job-1"
    assert claimed["status"] == "processing"

    buffer.update_status("job-1", "done", error_code=None, error_msg=None)
    assert buffer.get_by_job_id("job-1")[0]["status"] == "done"

    buffer.delete_by_job_id("job-1")
    assert buffer.get_by_job_id("job-1") == []


def test_metadata_buffer_saves_reads_and_updates(db_path: Path) -> None:
    JobsBuffer(str(db_path)).save({"job_id": "job-1", "file_path": "/files/report.pdf"})
    buffer = MetadataBuffer(str(db_path))

    buffer.save(
        {
            "job_id": "job-1",
            "path": "/files/report.pdf",
            "name": "report",
            "extension": "pdf",
            "size_bytes": 123,
        }
    )

    metadata = buffer.get_by_job_id("job-1")
    assert metadata[0]["name"] == "report"
    assert metadata[0]["extension"] == "pdf"

    buffer.update_status("job-1", "ignored", summary="short summary")
    metadata = buffer.get_by_job_id("job-1")
    assert metadata[0]["summary"] == "short summary"

    with pytest.raises(NotImplementedError):
        buffer.claim_next("discovered", "processing")


def test_chunks_buffer_saves_returns_sorted_rows_and_rejects_queue_methods(db_path: Path) -> None:
    JobsBuffer(str(db_path)).save({"job_id": "job-1", "file_path": "/files/report.pdf"})
    buffer = ChunksBuffer(str(db_path))

    buffer.save(
        {
            "job_id": "job-1",
            "chunk_index": 1,
            "text": "second chunk",
        }
    )
    buffer.save(
        {
            "job_id": "job-1",
            "chunk_index": 0,
            "text": "first chunk",
        }
    )

    chunks = buffer.get_by_job_id("job-1")
    assert [chunk["chunk_index"] for chunk in chunks] == [0, 1]
    assert [chunk["text"] for chunk in chunks] == ["first chunk", "second chunk"]

    with pytest.raises(NotImplementedError):
        buffer.claim_next("discovered", "processing")

    with pytest.raises(NotImplementedError):
        buffer.update_status("job-1", "done")


def test_vector_buffer_saves_and_decodes_vectors(db_path: Path) -> None:
    JobsBuffer(str(db_path)).save({"job_id": "job-1", "file_path": "/files/report.pdf"})
    buffer = VectorBuffer(str(db_path))

    buffer.save({"job_id": "job-1", "chunk_index": 0, "vector": [0.1, 0.2, 0.3]})
    buffer.save({"job_id": "job-1", "chunk_index": 1, "vector": [1.0, 2.0, 3.0]})

    vectors = buffer.get_by_job_id("job-1")
    assert [row["chunk_index"] for row in vectors] == [0, 1]
    assert vectors[0]["vector"] == [0.1, 0.2, 0.3]
    assert vectors[1]["vector"] == [1.0, 2.0, 3.0]

    with pytest.raises(NotImplementedError):
        buffer.claim_next("discovered", "processing")

    with pytest.raises(NotImplementedError):
        buffer.update_status("job-1", "done")
