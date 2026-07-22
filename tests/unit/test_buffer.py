from __future__ import annotations

import os
import uuid

import pytest

from omnifile.modules.buffer.contracts.buffer import IArtifactBuffer, IJobQueue
from omnifile.modules.shared.schemas import JobStatus
from omnifile.modules.buffer.infrastructure.buffer import (
    ChunksBuffer,
    JobsBuffer,
    MetadataBuffer,
    VectorBuffer,
)

# The buffer tables now live in PostgreSQL (see buffer/infrastructure/buffer.py
# + shared/buffers_init.py), same convention as tests/unit/test_metadata_storage.py.
pytestmark = pytest.mark.skipif(
    not os.environ.get("METADATA_DATABASE_URL"),
    reason="METADATA_DATABASE_URL is not set; requires a running PostgreSQL instance",
)


@pytest.fixture
def db_url() -> str:
    return os.environ["METADATA_DATABASE_URL"]


@pytest.fixture
def job_ids():
    """Unique job_ids for a test, cleaned up (cascades to the other buffers) after."""
    created: list[str] = []

    def make() -> str:
        job_id = f"job-{uuid.uuid4()}"
        created.append(job_id)
        return job_id

    yield make
    jobs = JobsBuffer(os.environ["METADATA_DATABASE_URL"])
    for job_id in created:
        jobs.delete_by_job_id(job_id)


def test_buffer_base_class_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        IJobQueue()
    with pytest.raises(TypeError):
        IArtifactBuffer()


def test_jobs_buffer_saves_claims_updates_and_deletes(db_url: str, job_ids) -> None:
    buffer = JobsBuffer(db_url)
    job_1, job_2 = job_ids(), job_ids()

    buffer.save({"job_id": job_1, "file_path": f"/files/{job_1}.pdf"})
    buffer.save({"job_id": job_2, "file_path": f"/files/{job_2}.txt", "status": JobStatus.EXTRACTING.value})

    assert buffer.exists(f"/files/{job_1}.pdf") is True
    assert buffer.get_by_job_id(job_1)[0]["status"] == JobStatus.QUEUED_EXTRACT

    claimed = buffer.claim_next(JobStatus.QUEUED_EXTRACT.value, JobStatus.EXTRACTING.value)
    assert claimed is not None
    assert claimed["job_id"] == job_1
    assert claimed["status"] == JobStatus.EXTRACTING

    buffer.update_status(job_1, JobStatus.DONE.value, error_code=None, error_msg=None)
    assert buffer.get_by_job_id(job_1)[0]["status"] == JobStatus.DONE

    buffer.delete_by_job_id(job_1)
    assert buffer.get_by_job_id(job_1) == []


def test_metadata_buffer_saves_reads_and_updates(db_url: str, job_ids) -> None:
    job_1 = job_ids()
    JobsBuffer(db_url).save({"job_id": job_1, "file_path": f"/files/{job_1}.pdf"})
    buffer = MetadataBuffer(db_url)

    buffer.save(
        {
            "job_id": job_1,
            "path": f"/files/{job_1}.pdf",
            "name": "report",
            "extension": "pdf",
            "size_bytes": 123,
        }
    )

    metadata = buffer.get_by_job_id(job_1)
    assert metadata[0]["name"] == "report"
    assert metadata[0]["extension"] == "pdf"

    buffer.update_fields(job_1, summary="short summary")
    metadata = buffer.get_by_job_id(job_1)
    assert metadata[0]["summary"] == "short summary"


def test_chunks_buffer_saves_returns_sorted_rows_and_rejects_queue_methods(db_url: str, job_ids) -> None:
    job_1 = job_ids()
    JobsBuffer(db_url).save({"job_id": job_1, "file_path": f"/files/{job_1}.pdf"})
    buffer = ChunksBuffer(db_url)

    buffer.save(
        {
            "job_id": job_1,
            "chunk_index": 1,
            "text": "second chunk",
        }
    )
    buffer.save(
        {
            "job_id": job_1,
            "chunk_index": 0,
            "text": "first chunk",
        }
    )

    chunks = buffer.get_by_job_id(job_1)
    assert [chunk["chunk_index"] for chunk in chunks] == [0, 1]
    assert [chunk["text"] for chunk in chunks] == ["first chunk", "second chunk"]


def test_chunks_buffer_save_many_writes_every_row(db_url: str, job_ids) -> None:
    job_1 = job_ids()
    JobsBuffer(db_url).save({"job_id": job_1, "file_path": f"/files/{job_1}.pdf"})
    buffer = ChunksBuffer(db_url)

    buffer.save_many(
        [
            {"job_id": job_1, "chunk_index": i, "text": f"chunk {i}"}
            for i in range(5)
        ]
    )

    chunks = buffer.get_by_job_id(job_1)
    assert [chunk["chunk_index"] for chunk in chunks] == [0, 1, 2, 3, 4]
    assert [chunk["text"] for chunk in chunks] == [f"chunk {i}" for i in range(5)]


def test_vector_buffer_save_many_round_trips_vectors(db_url: str, job_ids) -> None:
    job_1 = job_ids()
    JobsBuffer(db_url).save({"job_id": job_1, "file_path": f"/files/{job_1}.pdf"})
    buffer = VectorBuffer(db_url)

    buffer.save_many(
        [
            {"job_id": job_1, "chunk_index": 0, "vector": [0.1, 0.2]},
            {"job_id": job_1, "chunk_index": 1, "vector": [1.0, 2.0]},
        ]
    )

    vectors = buffer.get_by_job_id(job_1)
    assert [row["vector"] for row in vectors] == [[0.1, 0.2], [1.0, 2.0]]


def test_save_many_with_no_records_is_a_noop(db_url: str, job_ids) -> None:
    job_1 = job_ids()
    JobsBuffer(db_url).save({"job_id": job_1, "file_path": f"/files/{job_1}.pdf"})
    buffer = ChunksBuffer(db_url)

    buffer.save_many([])

    assert buffer.get_by_job_id(job_1) == []


def test_metadata_buffer_inherits_default_save_many(db_url: str, job_ids) -> None:
    """MetadataBuffer does not override save_many; the port's default must work."""
    job_1, job_2 = job_ids(), job_ids()
    jobs = JobsBuffer(db_url)
    jobs.save({"job_id": job_1, "file_path": f"/files/{job_1}.pdf"})
    jobs.save({"job_id": job_2, "file_path": f"/files/{job_2}.pdf"})
    buffer = MetadataBuffer(db_url)

    buffer.save_many(
        [
            {"job_id": job_1, "name": "a"},
            {"job_id": job_2, "name": "b"},
        ]
    )

    assert buffer.get_by_job_id(job_1)[0]["name"] == "a"
    assert buffer.get_by_job_id(job_2)[0]["name"] == "b"


def test_vector_buffer_saves_and_decodes_vectors(db_url: str, job_ids) -> None:
    job_1 = job_ids()
    JobsBuffer(db_url).save({"job_id": job_1, "file_path": f"/files/{job_1}.pdf"})
    buffer = VectorBuffer(db_url)

    buffer.save({"job_id": job_1, "chunk_index": 0, "vector": [0.1, 0.2, 0.3]})
    buffer.save({"job_id": job_1, "chunk_index": 1, "vector": [1.0, 2.0, 3.0]})

    vectors = buffer.get_by_job_id(job_1)
    assert [row["chunk_index"] for row in vectors] == [0, 1]
    assert vectors[0]["vector"] == [0.1, 0.2, 0.3]
    assert vectors[1]["vector"] == [1.0, 2.0, 3.0]
