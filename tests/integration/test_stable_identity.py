"""
Integration tests for stable file identity (job_id independent of content).

Covers the three things test_text_pipeline.py's existing idempotent-reindex
test doesn't: a REAL content edit re-using the same job_id (and leaving no
stale trailing chunks when the new content is shorter), a rename being
recognised as the same logical file rather than delete+reindex, and two
distinct files that happen to share content NOT being merged into one.

Same conventions as test_text_pipeline.py: real files, real discovery,
real embeddings, real PostgreSQL. Skipped without METADATA_DATABASE_URL.
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from omnifile.config.worker import WorkerConfig
from omnifile.modules.discoverer.domain.hashing import normalize_path
from omnifile.modules.text_indexing.application.factory import build_text_indexing_engine
from omnifile.modules.licensing.infrastructure.null_license_store import NullLicenseStore
from omnifile.modules.buffer.infrastructure.buffer import JobsBuffer
from omnifile.modules.shared.schemas import ImageAnalysis, JobStatus
from omnifile.modules.embedding.infrastructure.local_embedding import LocalEmbeddingService
from omnifile.modules.metadata_storage.infrastructure.postgres import PostgresMetadataDB
from omnifile.modules.metadata_storage.infrastructure.postgres_chunks import PostgresChunkStore

DATABASE_URL = os.environ.get("METADATA_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="METADATA_DATABASE_URL not set; set it to a running PostgreSQL to run this test",
)


@pytest.fixture(scope="module")
def embedder() -> LocalEmbeddingService:
    return LocalEmbeddingService(WorkerConfig().embedding_model_name)


@pytest.fixture
def metadata_db() -> PostgresMetadataDB:
    try:
        return PostgresMetadataDB(DATABASE_URL)
    except Exception as exc:  # pragma: no cover - env dependent
        pytest.skip(f"PostgreSQL unavailable: {exc}")


@pytest.fixture
def cleanup_jobs(metadata_db: PostgresMetadataDB):
    """Same pattern as test_text_pipeline.py: track and remove this test's
    rows afterwards, since the database is shared across the test session."""
    created: list[str] = []
    yield created
    jobs = JobsBuffer(DATABASE_URL)
    for job_id in created:
        try:
            metadata_db.delete_by_job_id(job_id)
        except Exception:  # pragma: no cover - best effort
            pass
        try:
            jobs.delete_by_job_id(job_id)
        except Exception:  # pragma: no cover - best effort
            pass


class _NoVisionClient:
    def analyze(self, image_path):
        return ImageAnalysis(caption="", text="", indexable=False)


def _build_pipeline(embedder: LocalEmbeddingService, metadata_db, vision_client=None, image_config=None):
    from omnifile.modules.storage.infrastructure.vectore_store_repo import PgVectorStore

    config = WorkerConfig(metadata_database_url=DATABASE_URL, embed_batch_size=16, image_analysis_workers=2)
    dim = len(embedder.embed([{"chunk_id": 0, "text": "probe"}], "probe")[0].vector)
    vector_store = PgVectorStore(dimension=dim, database_url=DATABASE_URL,
                                  embedding_model=config.embedding_model_name)
    chunk_store = PostgresChunkStore(DATABASE_URL)

    engine = build_text_indexing_engine(
        config, embedder=embedder, metadata_db=metadata_db,
        chunk_store=chunk_store, vector_store=vector_store,
        vision_client=vision_client or _NoVisionClient(),
        # Not testing Omni licensing here -- see test_text_pipeline.py's
        # _build_pipeline for why this must be an explicit no-op adapter,
        # not license_store=None (which means "use the real default").
        license_store=NullLicenseStore(),
        **({"image_config": image_config} if image_config is not None else {}),
    )
    return {
        "engine": engine, "jobs": JobsBuffer(DATABASE_URL),
        "vector_store": vector_store, "chunk_store": chunk_store,
    }


def _all_vector_ids(p, job_ids: list[str]) -> list[int]:
    return [vid for j in job_ids for vid in p["chunk_store"].get_vector_ids_by_job(j)]


def test_content_edit_reuses_job_id_and_drops_stale_chunks(
    tmp_path, embedder, metadata_db, cleanup_jobs
):
    docs = tmp_path / "corpus"
    docs.mkdir()
    target = docs / "notes.txt"
    # Long enough to reliably produce more than one chunk (chunk_size=512),
    # so shrinking it below can actually lose trailing chunks if the fix
    # regresses -- a single-chunk file wouldn't exercise that path.
    target.write_text(("Paragraph about retrieval and indexing. " * 40), encoding="utf-8")

    p = _build_pipeline(embedder, metadata_db)
    engine, jobs = p["engine"], p["jobs"]
    job_ids: list[str] = []

    try:
        assert engine.run_blocking(docs, recursive=True)["enqueued"] == 1
        first_done = jobs.list_by_status(JobStatus.DONE.value)
        assert len(first_done) == 1
        job_id = first_done[0]["job_id"]
        job_ids.append(job_id)
        cleanup_jobs.append(job_id)

        original_chunk_count = len(p["chunk_store"].get_vector_ids_by_job(job_id))
        assert original_chunk_count > 1, "test needs a multi-chunk file to be meaningful"

        # Real content edit, much shorter -- fewer chunks than before.
        target.write_text("A single short sentence now.", encoding="utf-8")

        assert engine.run_blocking(docs, recursive=True)["enqueued"] == 1

        # SAME job_id: identity survived the edit (the bug this branch fixes).
        by_path = metadata_db.get_by_path(normalize_path(target.resolve()))
        assert by_path is not None
        assert by_path.job_id == job_id

        done_after = jobs.list_by_status(JobStatus.DONE.value)
        assert len(done_after) == 1  # not two rows for one path

        new_vector_ids = p["chunk_store"].get_vector_ids_by_job(job_id)
        assert len(new_vector_ids) < original_chunk_count
        # No stale trailing chunks: the store's own count for this job_id
        # matches the new content exactly, not old-count-plus-new.
        chunks = p["chunk_store"].get_by_vector_ids(new_vector_ids)
        assert all("single short sentence" in c.text for c in chunks)
    finally:
        owned = _all_vector_ids(p, job_ids)
        if owned:
            p["vector_store"].remove(np.array(owned, dtype=np.int64))


def test_rename_preserves_job_id_and_vectors(tmp_path, embedder, metadata_db, cleanup_jobs):
    docs = tmp_path / "corpus"
    docs.mkdir()
    original = docs / "draft.txt"
    original.write_text("A document about hybrid search and reranking.", encoding="utf-8")

    p = _build_pipeline(embedder, metadata_db)
    engine, jobs = p["engine"], p["jobs"]
    job_ids: list[str] = []

    try:
        assert engine.run_blocking(docs, recursive=True)["enqueued"] == 1
        done = jobs.list_by_status(JobStatus.DONE.value)
        job_id = done[0]["job_id"]
        job_ids.append(job_id)
        cleanup_jobs.append(job_id)
        original_vector_ids = set(p["chunk_store"].get_vector_ids_by_job(job_id))

        renamed = docs / "final.txt"
        original.rename(renamed)

        assert engine.run_blocking(docs, recursive=True)["enqueued"] == 0  # content unchanged

        record = metadata_db.get_by_job_id(job_id)
        assert record is not None
        assert Path(record.basic.path).name == "final.txt"
        # name/extension are derived columns and must move with the path,
        # not just the raw `path` string -- see update_path's docstring.
        assert record.basic.name == "final"
        assert record.basic.extension == "txt"

        # path_normalized must also be refreshed: it's the column the cheap
        # discovery fast-path looks up by, so a stale value here would make
        # every scan AFTER this rename fall through to the expensive
        # rename-reconciliation path again, forever.
        by_new_path = metadata_db.get_by_path(normalize_path(str(renamed)))
        assert by_new_path is not None and by_new_path.job_id == job_id

        # No new row was created for the new path.
        assert len(jobs.list_by_status(JobStatus.DONE.value)) == 1

        # Same vectors -- a rename must not force re-embedding.
        assert set(p["chunk_store"].get_vector_ids_by_job(job_id)) == original_vector_ids
    finally:
        owned = _all_vector_ids(p, job_ids)
        if owned:
            p["vector_store"].remove(np.array(owned, dtype=np.int64))


def test_pre_existing_row_is_recognized_not_duplicated(tmp_path, metadata_db, cleanup_jobs):
    """A row written under the OLD content-derived job_id scheme (no identity
    columns populated) must be found by MetadataDB.get_by_path after the
    schema migration runs -- not treated as a brand-new file.

    Without the backfill in PostgresMetadataDB._ensure_schema, get_by_path's
    `WHERE path_normalized = %s` can never match a NULL path_normalized (SQL:
    NULL = 'x' is never true), so the very first post-upgrade scan of a
    pre-existing file would mint it a fresh job_id and fully re-index it,
    leaving the old row orphaned -- exactly the duplication bug this whole
    feature exists to fix, just moved to trigger once at upgrade time. This
    doesn't go through DiscoveryProducer.seed(): it only needs to prove the
    lookup itself works post-migration, which is where the bug actually was.
    """
    import psycopg
    from datetime import datetime, timezone

    target = tmp_path / "legacy.txt"
    target.write_text("Content indexed before the identity fix.", encoding="utf-8")
    resolved = target.resolve()
    legacy_job_id = "legacy-content-hash-abc123"  # shape of a pre-V1 job_id
    now = datetime.now(timezone.utc)

    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        # Simulates a row from before path_normalized/content_hash existed --
        # written with only the columns the OLD schema had.
        conn.execute(
            "INSERT INTO metadata (job_id, path, name, extension, size_bytes, "
            "last_modified, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (legacy_job_id, str(resolved), "legacy", "txt", resolved.stat().st_size,
             datetime.fromtimestamp(resolved.stat().st_mtime, tz=timezone.utc), now, now),
        )
    cleanup_jobs.append(legacy_job_id)

    # Constructing a fresh PostgresMetadataDB re-runs _ensure_schema, which is
    # exactly what happens when the app starts up after this branch ships --
    # the backfill must run here, not only at table-creation time.
    migrated_db = PostgresMetadataDB(DATABASE_URL)

    found = migrated_db.get_by_path(normalize_path(resolved))
    assert found is not None, "legacy row not found by path after migration -- would duplicate"
    assert found.job_id == legacy_job_id


def test_identical_content_at_different_paths_is_not_merged(
    tmp_path, embedder, metadata_db, cleanup_jobs
):
    """Two distinct files sharing byte-identical content must stay two
    distinct index entries -- guards against the rename heuristic treating
    a legitimate duplicate as a move of the first into the second."""
    docs = tmp_path / "corpus"
    docs.mkdir()
    shared_text = "Shared boilerplate template text, unmodified in both copies."
    (docs / "copy_a.txt").write_text(shared_text, encoding="utf-8")
    (docs / "copy_b.txt").write_text(shared_text, encoding="utf-8")

    p = _build_pipeline(embedder, metadata_db)
    engine, jobs = p["engine"], p["jobs"]
    job_ids: list[str] = []

    try:
        assert engine.run_blocking(docs, recursive=True)["enqueued"] == 2
        done = jobs.list_by_status(JobStatus.DONE.value)
        assert len(done) == 2
        job_ids.extend(j["job_id"] for j in done)
        cleanup_jobs.extend(job_ids)

        names = {Path(j["file_path"]).name for j in done}
        assert names == {"copy_a.txt", "copy_b.txt"}
        assert len({j["job_id"] for j in done}) == 2  # distinct identities
    finally:
        owned = _all_vector_ids(p, job_ids)
        if owned:
            p["vector_store"].remove(np.array(owned, dtype=np.int64))


class _TaggedVision:
    """Deterministic VLM whose output is distinguishable per instance --
    lets a test prove an image was actually RE-analyzed on a second pass,
    not silently skipped (see docs/CHANGELOG.md: extracted_images rows are
    keyed by (job_id, image_index), stable across a re-index, and the
    insert is ON CONFLICT DO NOTHING -- without clearing them first, a
    re-indexed image is never re-sent to the VLM)."""

    def __init__(self, tag: str) -> None:
        self.tag = tag
        self.calls = 0

    def analyze(self, image_path):
        self.calls += 1
        return ImageAnalysis(caption=f"caption {self.tag}", text=f"text {self.tag}", indexable=True)


def _png_bytes(color=(200, 40, 40)) -> bytes:
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (80, 60), color).save(buf, format="PNG")
    return buf.getvalue()


def test_content_edit_reanalyzes_existing_images_not_just_text(
    tmp_path, embedder, metadata_db, cleanup_jobs
):
    """The scenario a teammate asked about directly: editing a document's
    TEXT while its images stay the same index must still re-send those
    images to the VLM, not silently reuse stale captions from before the
    edit -- which is what happens if extracted_images isn't cleared before
    a re-index (image_id is stable, and the insert is ON CONFLICT DO
    NOTHING, so a pre-existing row is never re-queued for analysis)."""
    import pymupdf

    from omnifile.config.image_analysis import ImageAnalysisConfig

    docs = tmp_path / "corpus"
    docs.mkdir()
    target = docs / "report.pdf"

    def _write_pdf(sentence: str) -> None:
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, 72), sentence, fontsize=12)
        page.insert_image(pymupdf.Rect(72, 120, 220, 240), stream=_png_bytes())
        doc.save(str(target))
        doc.close()

    _write_pdf("Version one of the report.")

    image_config = ImageAnalysisConfig(scratch_dir=str(tmp_path / "img_scratch"))
    vision_v1 = _TaggedVision("V1")
    p = _build_pipeline(embedder, metadata_db, vision_client=vision_v1, image_config=image_config)
    job_ids: list[str] = []

    try:
        assert p["engine"].run_blocking(docs, recursive=True)["enqueued"] == 1
        done = p["jobs"].list_by_status(JobStatus.DONE.value)
        assert len(done) == 1
        job_id = done[0]["job_id"]
        job_ids.append(job_id)
        cleanup_jobs.append(job_id)
        assert vision_v1.calls == 1

        image_chunks_v1 = [c for c in p["chunk_store"].get_by_vector_ids(
            p["chunk_store"].get_vector_ids_by_job(job_id)
        ) if c.image_index >= 0]
        assert any("caption V1" in c.text for c in image_chunks_v1)

        # Edit only the TEXT; the embedded image itself is unchanged, so its
        # image_index in the re-extracted document is the same as before.
        _write_pdf("Version two of the report, text only changed.")

        # A fresh engine (new WorkerConfig instance), same database, with a
        # vision client that produces DISTINGUISHABLE output -- proves
        # whether the image was actually re-sent to the VLM this time.
        vision_v2 = _TaggedVision("V2")
        p2 = _build_pipeline(embedder, metadata_db, vision_client=vision_v2, image_config=image_config)
        assert p2["engine"].run_blocking(docs, recursive=True)["enqueued"] == 1

        done_after = p["jobs"].list_by_status(JobStatus.DONE.value)
        assert len(done_after) == 1
        assert done_after[0]["job_id"] == job_id  # same identity, per the funnel

        assert vision_v2.calls == 1, "image must be re-sent to the VLM on a real content edit"

        image_chunks_v2 = [c for c in p["chunk_store"].get_by_vector_ids(
            p["chunk_store"].get_vector_ids_by_job(job_id)
        ) if c.image_index >= 0]
        assert any("caption V2" in c.text for c in image_chunks_v2), (
            "image-derived chunk still holds the OLD caption -- the image was "
            "never re-analyzed"
        )
        assert not any("caption V1" in c.text for c in image_chunks_v2), (
            "stale pre-edit caption survived the re-index"
        )
    finally:
        owned = _all_vector_ids(p, job_ids)
        if owned:
            p["vector_store"].remove(np.array(owned, dtype=np.int64))


class _RecordingVision:
    """Records the path of every image it's asked to analyze -- lets a test
    assert exactly WHICH images were (not) re-sent to the VLM, not just how
    many. Caption includes the path stem so per-page origin is inspectable
    directly from the resulting chunk text too."""

    def __init__(self, tag: str) -> None:
        self.tag = tag
        self.seen_paths: list[str] = []

    def analyze(self, image_path):
        self.seen_paths.append(str(image_path))
        return ImageAnalysis(
            caption=f"caption {self.tag} {Path(image_path).stem}",
            text=f"text {self.tag}",
            indexable=True,
        )


def _write_multipage_pdf(path, page_texts: list[str]) -> None:
    """Each page gets a DIFFERENT image (distinct pixel color), not just
    different text -- PDFExtractor.extract_images dedupes by xref across the
    whole document, so identical image bytes on every page would collapse
    into a SINGLE embedded image (reused xref), not one per page, and every
    "one image per page" assumption in these tests would silently test the
    wrong thing."""
    import pymupdf

    doc = pymupdf.open()
    for i, text in enumerate(page_texts):
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=12)
        color = ((i * 60) % 256, (i * 90 + 40) % 256, (i * 130 + 80) % 256)
        page.insert_image(pymupdf.Rect(72, 120, 220, 240), stream=_png_bytes(color))
    doc.save(str(path))
    doc.close()


def test_multipage_edit_only_reprocesses_the_changed_page(
    tmp_path, embedder, metadata_db, cleanup_jobs
):
    """The exact scenario asked about directly: a multi-page document, each
    page with its own text AND its own embedded image, edited on ONE page
    only. Every other page's chunks/vectors must be byte-identical before
    and after, and the VLM must only be called for the edited page's image."""
    from omnifile.config.image_analysis import ImageAnalysisConfig

    docs = tmp_path / "corpus"
    docs.mkdir()
    target = docs / "report.pdf"
    image_config = ImageAnalysisConfig(scratch_dir=str(tmp_path / "img_scratch"))

    _write_multipage_pdf(target, [
        "Page one, version one.",
        "Page two, version one.",
        "Page three, version one.",
    ])

    vision_v1 = _RecordingVision("V1")
    p = _build_pipeline(embedder, metadata_db, vision_client=vision_v1, image_config=image_config)
    job_ids: list[str] = []

    try:
        assert p["engine"].run_blocking(docs, recursive=True)["enqueued"] == 1
        done = p["jobs"].list_by_status(JobStatus.DONE.value)
        assert len(done) == 1
        job_id = done[0]["job_id"]
        job_ids.append(job_id)
        cleanup_jobs.append(job_id)
        assert len(vision_v1.seen_paths) == 3  # one image per page, all new

        all_vector_ids_before = set(p["chunk_store"].get_vector_ids_by_job(job_id))
        chunks_before = p["chunk_store"].get_by_vector_ids(list(all_vector_ids_before))
        vector_ids_by_page_before = {
            page: {c.vector_id for c in chunks_before if c.page_number == page}
            for page in (1, 2, 3)
        }
        assert all(vector_ids_by_page_before.values())  # every page produced something

        # Edit ONLY page 2's text; its image and every other page are untouched.
        _write_multipage_pdf(target, [
            "Page one, version one.",
            "Page two, version TWO -- this changed.",
            "Page three, version one.",
        ])

        vision_v2 = _RecordingVision("V2")
        p2 = _build_pipeline(embedder, metadata_db, vision_client=vision_v2, image_config=image_config)
        assert p2["engine"].run_blocking(docs, recursive=True)["enqueued"] == 1

        done_after = p["jobs"].list_by_status(JobStatus.DONE.value)
        assert len(done_after) == 1
        assert done_after[0]["job_id"] == job_id  # same identity

        # Only page 2's image was ever handed to the VLM this run.
        assert len(vision_v2.seen_paths) == 1, (
            f"expected exactly 1 image re-analyzed (page 2's), got "
            f"{len(vision_v2.seen_paths)}: {vision_v2.seen_paths}"
        )

        all_vector_ids_after = set(p["chunk_store"].get_vector_ids_by_job(job_id))
        chunks_after = p["chunk_store"].get_by_vector_ids(list(all_vector_ids_after))
        vector_ids_by_page_after = {
            page: {c.vector_id for c in chunks_after if c.page_number == page}
            for page in (1, 2, 3)
        }

        # Pages 1 and 3: byte-identical vector ids -- untouched by the re-index.
        assert vector_ids_by_page_after[1] == vector_ids_by_page_before[1]
        assert vector_ids_by_page_after[3] == vector_ids_by_page_before[3]

        # Page 2: different content, so different vector ids, and the new
        # text/caption are present, the old ones gone.
        assert vector_ids_by_page_after[2] != vector_ids_by_page_before[2]
        page2_texts_after = [c.text for c in chunks_after if c.page_number == 2]
        assert any("version TWO" in t for t in page2_texts_after)
        assert not any("version one" in t and "Page two" in t for t in page2_texts_after)
        assert any("caption V2" in t for t in page2_texts_after)
        assert not any("caption V1" in t for t in page2_texts_after)

        # Untouched pages' text is still exactly what it always was.
        page1_texts_after = [c.text for c in chunks_after if c.page_number == 1]
        assert any("Page one, version one" in t for t in page1_texts_after)
        assert any("caption V1" in t for t in page1_texts_after)
    finally:
        owned = _all_vector_ids(p, job_ids)
        if owned:
            p["vector_store"].remove(np.array(owned, dtype=np.int64))


def test_multipage_first_index_processes_every_page(tmp_path, embedder, metadata_db, cleanup_jobs):
    """No stored page hashes exist yet on a first-time index -- every page
    must fall into the 'changed' bucket and be fully processed, exactly as
    it always was, not silently skipped for having 'no prior version'."""
    from omnifile.config.image_analysis import ImageAnalysisConfig

    docs = tmp_path / "corpus"
    docs.mkdir()
    target = docs / "report.pdf"
    _write_multipage_pdf(target, ["Page one.", "Page two.", "Page three."])

    vision = _RecordingVision("FIRST")
    image_config = ImageAnalysisConfig(scratch_dir=str(tmp_path / "img_scratch"))
    p = _build_pipeline(embedder, metadata_db, vision_client=vision, image_config=image_config)
    job_ids: list[str] = []

    try:
        assert p["engine"].run_blocking(docs, recursive=True)["enqueued"] == 1
        done = p["jobs"].list_by_status(JobStatus.DONE.value)
        job_id = done[0]["job_id"]
        job_ids.append(job_id)
        cleanup_jobs.append(job_id)

        assert len(vision.seen_paths) == 3  # every page's image analyzed

        chunks = p["chunk_store"].get_by_vector_ids(p["chunk_store"].get_vector_ids_by_job(job_id))
        pages_with_chunks = {c.page_number for c in chunks}
        assert pages_with_chunks == {1, 2, 3}

        stored_hashes = metadata_db.get_page_hashes(job_id)
        assert set(stored_hashes) == {1, 2, 3}
    finally:
        owned = _all_vector_ids(p, job_ids)
        if owned:
            p["vector_store"].remove(np.array(owned, dtype=np.int64))


def test_deleted_page_cleans_up_its_chunks_and_images(tmp_path, embedder, metadata_db, cleanup_jobs):
    """A page removed from the END of the document (pages 1/2 kept exactly
    as they were) must not leave page 3's old chunks/vectors/images
    orphaned, and its stale page-hash entry must be dropped too. Page
    numbers are otherwise untouched here on purpose -- isolates the
    stale-page cleanup path from the "numbering shifts on insert/delete"
    limitation (docs/CHANGELOG.md), which is a separate, accepted concern."""
    from omnifile.config.image_analysis import ImageAnalysisConfig

    docs = tmp_path / "corpus"
    docs.mkdir()
    target = docs / "report.pdf"
    image_config = ImageAnalysisConfig(scratch_dir=str(tmp_path / "img_scratch"))

    _write_multipage_pdf(target, ["Page one.", "Page two.", "Page three."])

    vision_v1 = _RecordingVision("V1")
    p = _build_pipeline(embedder, metadata_db, vision_client=vision_v1, image_config=image_config)
    job_ids: list[str] = []

    try:
        assert p["engine"].run_blocking(docs, recursive=True)["enqueued"] == 1
        job_id = p["jobs"].list_by_status(JobStatus.DONE.value)[0]["job_id"]
        job_ids.append(job_id)
        cleanup_jobs.append(job_id)
        assert set(metadata_db.get_page_hashes(job_id)) == {1, 2, 3}
        vector_ids_before = set(p["chunk_store"].get_vector_ids_by_job(job_id))
        # Capture page attribution BEFORE the deletion -- querying an
        # already-deleted vector_id afterwards returns nothing to index into.
        chunks_before = p["chunk_store"].get_by_vector_ids(list(vector_ids_before))
        page_of_before = {c.vector_id: c.page_number for c in chunks_before}

        # The trailing page is removed; pages 1 and 2 are byte-identical to
        # before, so they should be skipped, not just "also happen to match".
        _write_multipage_pdf(target, ["Page one.", "Page two."])

        vision_v2 = _RecordingVision("V2")
        p2 = _build_pipeline(embedder, metadata_db, vision_client=vision_v2, image_config=image_config)
        assert p2["engine"].run_blocking(docs, recursive=True)["enqueued"] == 1
        assert len(vision_v2.seen_paths) == 0  # nothing changed, nothing re-sent to the VLM

        chunks_after = p["chunk_store"].get_by_vector_ids(
            p["chunk_store"].get_vector_ids_by_job(job_id)
        )
        pages_with_chunks_after = {c.page_number for c in chunks_after}
        assert pages_with_chunks_after == {1, 2}
        assert "Page three" not in " | ".join(c.text for c in chunks_after)

        # Pages 1/2's vector ids are untouched -- only page 3's are gone.
        vector_ids_after = set(p["chunk_store"].get_vector_ids_by_job(job_id))
        assert vector_ids_after < vector_ids_before
        assert vector_ids_after == {
            vid for vid in vector_ids_before if page_of_before[vid] != 3
        }

        # Page 3's stale hash entry is gone, not left pointing at nothing.
        assert set(metadata_db.get_page_hashes(job_id)) == {1, 2}
    finally:
        owned = _all_vector_ids(p, job_ids)
        if owned:
            p["vector_store"].remove(np.array(owned, dtype=np.int64))
