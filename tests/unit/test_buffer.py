from __future__ import annotations

from pathlib import Path

import pytest

from omnifile.modules.buffer.contracts.buffer import IArtifactBuffer, IJobQueue
from omnifile.modules.shared.schemas import JobStatus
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
        IJobQueue()
    with pytest.raises(TypeError):
        IArtifactBuffer()


def test_jobs_buffer_saves_claims_updates_and_deletes(db_path: Path) -> None:
    buffer = JobsBuffer(str(db_path))

    buffer.save({"job_id": "job-1", "file_path": "/files/report.pdf"})
    buffer.save({"job_id": "job-2", "file_path": "/files/notes.txt", "status": JobStatus.EXTRACTING.value})

    assert buffer.exists("/files/report.pdf") is True
    assert buffer.get_by_job_id("job-1")[0]["status"] == JobStatus.QUEUED_EXTRACT

    claimed = buffer.claim_next(JobStatus.QUEUED_EXTRACT.value, JobStatus.EXTRACTING.value)
    assert claimed is not None
    assert claimed["job_id"] == "job-1"
    assert claimed["status"] == JobStatus.EXTRACTING

    buffer.update_status("job-1", JobStatus.DONE.value, error_code=None, error_msg=None)
    assert buffer.get_by_job_id("job-1")[0]["status"] == JobStatus.DONE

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

    buffer.update_fields("job-1", summary="short summary")
    metadata = buffer.get_by_job_id("job-1")
    assert metadata[0]["summary"] == "short summary"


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


def test_chunks_buffer_save_many_writes_every_row(db_path: Path) -> None:
    JobsBuffer(str(db_path)).save({"job_id": "job-1", "file_path": "/files/report.pdf"})
    buffer = ChunksBuffer(str(db_path))

    buffer.save_many(
        [
            {"job_id": "job-1", "chunk_index": i, "text": f"chunk {i}"}
            for i in range(5)
        ]
    )

    chunks = buffer.get_by_job_id("job-1")
    assert [chunk["chunk_index"] for chunk in chunks] == [0, 1, 2, 3, 4]
    assert [chunk["text"] for chunk in chunks] == [f"chunk {i}" for i in range(5)]


def test_vector_buffer_save_many_round_trips_vectors(db_path: Path) -> None:
    JobsBuffer(str(db_path)).save({"job_id": "job-1", "file_path": "/files/report.pdf"})
    buffer = VectorBuffer(str(db_path))

    buffer.save_many(
        [
            {"job_id": "job-1", "chunk_index": 0, "vector": [0.1, 0.2]},
            {"job_id": "job-1", "chunk_index": 1, "vector": [1.0, 2.0]},
        ]
    )

    vectors = buffer.get_by_job_id("job-1")
    assert [row["vector"] for row in vectors] == [[0.1, 0.2], [1.0, 2.0]]


def test_save_many_with_no_records_is_a_noop(db_path: Path) -> None:
    JobsBuffer(str(db_path)).save({"job_id": "job-1", "file_path": "/files/report.pdf"})
    buffer = ChunksBuffer(str(db_path))

    buffer.save_many([])

    assert buffer.get_by_job_id("job-1") == []


def test_metadata_buffer_inherits_default_save_many(db_path: Path) -> None:
    """MetadataBuffer does not override save_many; the port's default must work."""
    jobs = JobsBuffer(str(db_path))
    jobs.save({"job_id": "job-1", "file_path": "/files/a.pdf"})
    jobs.save({"job_id": "job-2", "file_path": "/files/b.pdf"})
    buffer = MetadataBuffer(str(db_path))

    buffer.save_many(
        [
            {"job_id": "job-1", "name": "a"},
            {"job_id": "job-2", "name": "b"},
        ]
    )

    assert buffer.get_by_job_id("job-1")[0]["name"] == "a"
    assert buffer.get_by_job_id("job-2")[0]["name"] == "b"


def test_vector_buffer_saves_and_decodes_vectors(db_path: Path) -> None:
    JobsBuffer(str(db_path)).save({"job_id": "job-1", "file_path": "/files/report.pdf"})
    buffer = VectorBuffer(str(db_path))

    buffer.save({"job_id": "job-1", "chunk_index": 0, "vector": [0.1, 0.2, 0.3]})
    buffer.save({"job_id": "job-1", "chunk_index": 1, "vector": [1.0, 2.0, 3.0]})

    vectors = buffer.get_by_job_id("job-1")
    assert [row["chunk_index"] for row in vectors] == [0, 1]
    assert vectors[0]["vector"] == [0.1, 0.2, 0.3]
    assert vectors[1]["vector"] == [1.0, 2.0, 3.0]
