"""ExtractionWorker: chunks per-page/slide (not one joined string), so
page_number/section_title survive into the permanently stored chunk.

Requires a running PostgreSQL instance: set METADATA_DATABASE_URL (same
convention as tests/unit/test_metadata_storage.py). Skipped otherwise.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from langchain_core.documents import Document

from omnifile.config.worker import WorkerConfig
from omnifile.modules.buffer.infrastructure.buffer import (
    ChunksBuffer,
    ExtractedImagesQueue,
    JobsBuffer,
    MetadataBuffer,
)
from omnifile.modules.chunker.infrastructure.chunker import RecursiveChunker
from omnifile.modules.shared.schemas import JobStatus
from omnifile.modules.text_indexing.application.stage_workers import ExtractionWorker

pytestmark = pytest.mark.skipif(
    not os.environ.get("METADATA_DATABASE_URL"),
    reason="METADATA_DATABASE_URL is not set; requires a running PostgreSQL instance",
)


class FakeMultiPageExtractor:
    """Stands in for ExtractionOrchestrator: returns one Document per page,
    with "page" metadata, exactly like PDFExtractor does for a real PDF."""

    def __init__(self, documents: list[Document]) -> None:
        self._documents = documents

    def extract(self, path: Path) -> list[Document]:
        return self._documents


@pytest.fixture
def env(tmp_path):
    job_id = f"job-extract-{uuid.uuid4()}"
    db_url = os.environ["METADATA_DATABASE_URL"]
    jobs = JobsBuffer(db_url)
    chunks_buffer = ChunksBuffer(db_url)
    metadata_buffer = MetadataBuffer(db_url)
    extracted_images = ExtractedImagesQueue(db_url)

    file_path = tmp_path / "doc.pdf"
    jobs.save({"job_id": job_id, "file_path": str(file_path),
               "status": JobStatus.QUEUED_EXTRACT.value})
    metadata_buffer.save({"job_id": job_id, "path": str(file_path),
                          "name": "doc", "extension": "pdf"})

    documents = [
        Document(page_content="# Overview\n\nThis is page one of the document.",
                 metadata={"source": str(file_path), "page": 1}),
        Document(page_content="# Details\n\nThis is page two of the document.",
                 metadata={"source": str(file_path), "page": 2}),
    ]
    extractor = FakeMultiPageExtractor(documents)
    chunker = RecursiveChunker(chunk_size=512, chunk_overlap=0)
    worker = ExtractionWorker(jobs, chunks_buffer, metadata_buffer, extracted_images, extractor, chunker,
                              WorkerConfig(metadata_database_url=db_url))

    yield {"worker": worker, "jobs": jobs, "chunks_buffer": chunks_buffer, "job_id": job_id}

    jobs.delete_by_job_id(job_id)  # cascades to the buffer tables


def test_chunks_are_attributed_to_the_correct_page(env):
    assert env["worker"].run_once() is True

    rows = env["chunks_buffer"].get_by_job_id(env["job_id"])
    assert len(rows) == 2

    page_one = next(r for r in rows if "page one" in r["text"])
    page_two = next(r for r in rows if "page two" in r["text"])
    assert page_one["page_number"] == 1
    assert page_two["page_number"] == 2


def test_chunk_indices_increment_continuously_across_pages(env):
    env["worker"].run_once()
    rows = env["chunks_buffer"].get_by_job_id(env["job_id"])
    assert sorted(r["chunk_index"] for r in rows) == list(range(len(rows)))


def test_section_titles_from_markdown_headers_are_populated(env):
    env["worker"].run_once()
    rows = env["chunks_buffer"].get_by_job_id(env["job_id"])

    page_one = next(r for r in rows if "page one" in r["text"])
    page_two = next(r for r in rows if "page two" in r["text"])
    assert page_one["section_title"] == "Overview"
    assert page_two["section_title"] == "Details"


def test_job_advances_to_queued_embed(env):
    env["worker"].run_once()
    assert env["jobs"].get_by_job_id(env["job_id"])[0]["status"] == JobStatus.QUEUED_EMBED.value
