"""REAL end-to-end test for the VLM image-analysis path.

Everything is production except the VLM itself, which is a deterministic fake
(no network / no model): real discovery, real extraction (including pulling an
image out of a PDF), the real barrier/fan-in, real embeddings, and the real
PostgreSQL + pgvector stores. Proves the two things the feature promises:

    1. a standalone image becomes searchable chunks under its own job, and
    2. an image embedded in a document becomes chunks under the DOCUMENT's job
       (image_index >= 0), stored atomically alongside the document's text.

Requires METADATA_DATABASE_URL pointing at a PostgreSQL+pgvector server; skipped
otherwise (same convention as the other DB-backed tests).
"""
from __future__ import annotations

import io
import os

import pymupdf
import pytest
from PIL import Image

from omnifile.config.worker import WorkerConfig
from omnifile.modules.embedding.infrastructure.local_embedding import (
    LocalEmbeddingService,
)
from omnifile.modules.metadata_storage.infrastructure.postgres import PostgresMetadataDB
from omnifile.modules.metadata_storage.infrastructure.postgres_chunks import (
    PostgresChunkStore,
)
from omnifile.modules.shared.schemas import ImageAnalysis, JobStatus
from omnifile.modules.storage.infrastructure.vectore_store_repo import PgVectorStore
from omnifile.modules.text_indexing.application.factory import build_text_indexing_engine
from omnifile.modules.licensing.infrastructure.null_license_store import NullLicenseStore

DATABASE_URL = os.environ.get("METADATA_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="METADATA_DATABASE_URL not set; requires PostgreSQL + pgvector",
)


class FakeVision:
    """Deterministic VLM: every image gets the same recognisable caption/text so
    the resulting chunks are easy to find in the permanent store."""

    CAPTION = "SENTINELCAPTION a red rectangle"
    TEXT = "SENTINELTEXT transcribed words"

    def analyze(self, image_path):
        return ImageAnalysis(caption=self.CAPTION, text=self.TEXT, indexable=True)


@pytest.fixture(scope="module")
def embedder():
    return LocalEmbeddingService(WorkerConfig().embedding_model_name)


def _png_bytes(color=(200, 40, 40)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (80, 60), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_corpus(folder):
    # a standalone image file
    (folder / "photo.png").write_bytes(_png_bytes((10, 200, 10)))
    # a PDF with text AND an embedded image
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Quarterly report. Revenue grew across all regions.", fontsize=12)
    page.insert_image(pymupdf.Rect(72, 120, 220, 240), stream=_png_bytes())
    doc.save(str(folder / "report.pdf"))
    doc.close()


def _job_ids_under(database_url: str, path_prefix: str) -> list[str]:
    """job_ids whose metadata.path is under ``path_prefix``.

    This database is SHARED with real product usage (whatever folder a user
    has indexed lives in the same ``metadata``/``chunks``/``vectors`` tables),
    so a test must never operate on "every job_id it can see" -- only on the
    ones it itself created. ``tmp_path`` is unique per test run, so a path-
    prefix match is an exact, collision-free scope.
    """
    import psycopg

    with psycopg.connect(database_url) as conn:
        rows = conn.execute(
            "SELECT job_id FROM metadata WHERE path LIKE %s",
            (path_prefix.replace("\\", "\\\\").replace("%", r"\%") + "%",),
        ).fetchall()
    return [r[0] for r in rows]


def test_images_become_searchable_chunks(tmp_path, embedder):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    _make_corpus(corpus)

    metadata_db = PostgresMetadataDB(DATABASE_URL)
    chunk_store = PostgresChunkStore(DATABASE_URL)
    # Probe dim so the shared vectors table width matches the model.
    dim = len(embedder.embed([{"chunk_id": 0, "text": "probe"}], "probe")[0].vector)
    vector_store = PgVectorStore(dimension=dim, database_url=DATABASE_URL)

    config = WorkerConfig(
        metadata_database_url=DATABASE_URL,
        image_analysis_workers=2,
        embed_batch_size=16,
    )
    engine = build_text_indexing_engine(
        config,
        embedder=embedder,
        metadata_db=metadata_db,
        chunk_store=chunk_store,
        vector_store=vector_store,
        vision_client=FakeVision(),
        image_config=_image_config(tmp_path),
        # Not testing Omni licensing here -- see
        # tests/integration/test_text_pipeline.py's _build_pipeline for why
        # this must be an explicit no-op adapter, not license_store=None.
        license_store=NullLicenseStore(),
    )

    job_ids: list[str] = []
    try:
        final = engine.run_blocking(corpus, recursive=True)
        # every job reached a terminal state, none stuck at the barrier
        assert final["counts"].get(JobStatus.FAILED.value, 0) == 0
        assert JobStatus.ANALYZING_IMAGES.value not in final["counts"]

        # Scope to exactly the jobs THIS test created -- never touch (read or
        # write) anything else that happens to be in this shared database.
        job_ids = _job_ids_under(DATABASE_URL, str(corpus))
        assert len(job_ids) == 2, f"expected 2 indexed files, found {len(job_ids)}"

        own_chunks = [c for c in chunk_store.get_all() if c.job_id in set(job_ids)]

        image_chunks = [c for c in own_chunks if c.source_kind == "image"]
        text_chunks = [c for c in own_chunks if c.source_kind == "text"]

        # both the standalone image and the PDF's embedded image produced image chunks
        assert len(image_chunks) >= 2
        assert all(FakeVision.CAPTION.split()[0] in c.text for c in image_chunks)
        # image chunks carry a real image_index (>= 0), text chunks are -1
        assert all(c.image_index >= 0 for c in image_chunks)
        assert all(c.image_index == -1 for c in text_chunks)

        # the PDF job carries BOTH text chunks and image chunks (stored together)
        by_job: dict[str, set[str]] = {}
        for c in own_chunks:
            by_job.setdefault(c.job_id, set()).add(c.source_kind)
        assert any(kinds == {"text", "image"} for kinds in by_job.values())

        # vectors exist for every stored chunk (resolvable end to end)
        for c in own_chunks:
            assert c.vector_id in vector_store
    finally:
        for job_id in job_ids:
            try:
                ids = chunk_store.get_vector_ids_by_job(job_id)
                if ids:
                    import numpy as np

                    vector_store.remove(np.array(ids, dtype=np.int64))
                metadata_db.delete_by_job_id(job_id)
            except Exception:
                pass
        from omnifile.modules.buffer.infrastructure.buffer import JobsBuffer

        jobs = JobsBuffer(DATABASE_URL)
        for job_id in job_ids:
            try:
                jobs.delete_by_job_id(job_id)
            except Exception:
                pass


def _image_config(tmp_path):
    from omnifile.config.image_analysis import ImageAnalysisConfig

    return ImageAnalysisConfig(scratch_dir=str(tmp_path / "img_scratch"))
