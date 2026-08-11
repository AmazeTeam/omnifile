"""
Image-analysis stage worker (VLM).

Purpose:
    Consumer loop that turns one image into searchable text. It claims an image
    from one of two sources, runs the VLM once, and -- when the image carries
    meaningful content -- writes the result (caption + transcription) as chunk
    rows so it flows through the normal embed/store path like any other text.

Two sources, one worker:
    - Standalone image files: their own job in the Jobs Buffer
      (queued_analyze_image). The image *is* the file; its chunks belong to its
      own job_id (image_index = 0). After analysis it advances to queued_embed
      (or, if non-indexable, still to queued_embed with no chunks -- the
      EmbeddingWorker forwards a chunk-less job to storage so its metadata is
      recorded).
    - Images extracted from documents: rows in the ExtractedImagesQueue, keyed
      by the PARENT document's job_id. Their chunks are written under that
      parent (image_index = the image's index), and the parent is held in
      ANALYZING_IMAGES until every one of its images is terminal -- the fan-in
      barrier that keeps a document's text + image chunks stored atomically.

Retry policy:
    Transient VLM failures are retried inline by the vision client
    (ImageAnalysisConfig.max_retries). Beyond that:
    - a standalone image job is marked FAILED and the normal job-level
      housekeeping retry (error_policies) applies;
    - an embedded image row is marked FAILED terminally and does NOT get a
      housekeeping requeue -- re-running it after its parent had already been
      released would break the atomic-store guarantee. Its parent proceeds
      without that one image. (Housekeeping still recovers a *stuck*, still
      non-terminal row, which by definition leaves the parent parked.)

Called by:
    - text_indexing.application.worker_orchestrator.WorkerOrchestrator runs
      run_once() in a dedicated thread loop, exactly like the text stage workers.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from omnifile.modules.shared import error_policies as codes
from omnifile.modules.shared.schemas import ImageAnalysis, JobStatus

if TYPE_CHECKING:
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.buffer.contracts.buffer import (
        IArtifactBuffer,
        IImageJobQueue,
        IJobQueue,
    )
    from omnifile.modules.chunker.contracts.chunker import IChunker
    from omnifile.modules.image_analysis.contracts.vision_client import IVisionClient
    from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore
    from omnifile.modules.storage.contracts.vector_store import IVectorStore

logger = logging.getLogger(__name__)

# image_index used for a standalone image (the image is its own file, so it is
# "image 0" of itself); embedded images carry their real index within the doc.
_STANDALONE_IMAGE_INDEX = 0


class ImageWorker:
    """
    Responsibility:
        Advance one image (standalone job or extracted-image row) through VLM
        analysis, writing its caption + transcription as chunk rows.

    Collaborators:
        JobsBuffer (IJobQueue, standalone jobs); ExtractedImagesQueue
        (IImageJobQueue, embedded images + barrier release); ChunksBuffer
        (IArtifactBuffer); IVisionClient (the VLM); IChunker; MetadataBuffer
        (standalone enrichment).

    Expected lifecycle:
        Long-lived; created by the factory and polled in a thread loop by the
        WorkerOrchestrator until shutdown.
    """

    def __init__(
        self,
        jobs: "IJobQueue",
        extracted_images: "IImageJobQueue",
        chunks_buffer: "IArtifactBuffer",
        metadata_buffer: "IArtifactBuffer",
        vision_client: "IVisionClient",
        chunker: "IChunker",
        config: "WorkerConfig",
        vector_buffer: "IArtifactBuffer | None" = None,
        chunk_store: "ChunkStore | None" = None,
        vector_store: "IVectorStore | None" = None,
    ) -> None:
        self._jobs = jobs
        self._extracted_images = extracted_images
        self._chunks_buffer = chunks_buffer
        self._metadata_buffer = metadata_buffer
        self._vision = vision_client
        self._chunker = chunker
        self._config = config
        # Standalone-image re-index only: a standalone image file always
        # writes its chunks at image_index 0 (there's only ever one image),
        # so unlike ExtractionWorker's per-page scoping, this only ever needs
        # a plain whole-job clear before re-analyzing -- but it still needs
        # one, for the same reason ExtractionWorker's transient-buffer clear
        # does: chunks_buffer/chunks/vectors persistence all UPSERT by
        # (job_id, image_index, chunk_index), so if the new analysis produces
        # FEWER chunks than the old one, the excess old chunk_index values
        # are never touched and linger as stale content. Optional so a caller
        # that never re-indexes under a reused job_id (e.g. a from-scratch
        # test) can omit them, degrading to "never clears," which only risks
        # staleness on a re-index, not on a first-time analysis. See
        # docs/CHANGELOG.md.
        self._vector_buffer = vector_buffer
        self._chunk_store = chunk_store
        self._vector_store = vector_store

    def set_vision_client(self, vision_client: "IVisionClient") -> None:
        """Swap the VLM client this worker's already-running threads use.

        A plain attribute reassignment, not a lock -- a thread mid-``run_once()``
        already holds whatever ``self._vision`` was at the moment it read it, so
        this is effectively atomic under the GIL, same reasoning as
        ``apps/api/routes/settings.py``'s ``_rebuild_answer_service``. Lets a
        Settings VLM change reach the already-running indexing engine instead
        of only taking effect on the next backend start.
        """
        self._vision = vision_client

    def run_once(self) -> bool:
        """Process one image if available: standalone jobs first, then extracted
        images. Returns True if one was claimed and handled (success or recorded
        failure); False if both sources were empty."""
        job = self._jobs.claim_next(
            JobStatus.QUEUED_ANALYZE_IMAGE.value, JobStatus.ANALYZING_IMAGE.value
        )
        if job is not None:
            return self._process_standalone(job)

        image_row = self._extracted_images.claim_next(
            JobStatus.QUEUED_ANALYZE_IMAGE.value, JobStatus.ANALYZING_IMAGE.value
        )
        if image_row is not None:
            return self._process_embedded(image_row)

        return False

    # ── standalone image files ────────────────────────────────────────────
    def _process_standalone(self, job: dict) -> bool:
        job_id = job["job_id"]
        path = Path(job["file_path"])
        self._clear_stale_standalone_chunks(job_id)
        try:
            analysis = self._vision.analyze(path)
        except Exception as exc:  # noqa: BLE001 - record & let housekeeping retry
            logger.exception("Image analysis failed for %s", path)
            self._jobs.update_status(
                job_id,
                JobStatus.FAILED.value,
                error_code=codes.ERR_IMAGE_ANALYSIS_FAILED,
                error_msg=str(exc)[:1000],
            )
            return True

        n = self._write_chunks_if_indexable(
            job_id, _STANDALONE_IMAGE_INDEX, page_number=None, analysis=analysis
        )
        # Enrich the file's own metadata with what the VLM saw.
        if analysis.caption:
            self._metadata_buffer.update_fields(
                job_id, title=path.stem, summary=analysis.caption[:500]
            )
        # Always advance to embedding: indexable -> embed its chunks;
        # non-indexable -> no chunks, EmbeddingWorker forwards it to storage so
        # the file's metadata is still recorded.
        self._jobs.update_status(
            job_id, JobStatus.QUEUED_EMBED.value, error_code=None, error_msg=None
        )
        logger.info(
            "Analyzed standalone image %s (indexable=%s, %d chunk(s))",
            path.name, analysis.indexable, n,
        )
        return True

    # ── images extracted from documents ───────────────────────────────────
    def _process_embedded(self, image_row: dict) -> bool:
        image_id = image_row["image_id"]
        parent_job_id = image_row["job_id"]
        image_index = image_row.get("image_index") or 0
        page_number = image_row.get("page_number")
        path = Path(image_row["image_path"])

        try:
            analysis = self._vision.analyze(path)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Image analysis failed for embedded image %s", image_id)
            # Terminal failure: do NOT leave it for a housekeeping requeue (see
            # module docstring). Mark done→failed, then let the parent proceed.
            self._extracted_images.update_status(
                image_id,
                JobStatus.FAILED.value,
                error_code=codes.ERR_IMAGE_ANALYSIS_FAILED,
                error_msg=str(exc)[:1000],
            )
            self._release_parent(parent_job_id)
            return True

        n = self._write_chunks_if_indexable(
            parent_job_id, image_index, page_number, analysis
        )
        self._extracted_images.update_status(
            image_id, JobStatus.DONE.value, error_code=None, error_msg=None
        )
        self._release_parent(parent_job_id)
        logger.info(
            "Analyzed image %d of job %s (indexable=%s, %d chunk(s))",
            image_index, parent_job_id, analysis.indexable, n,
        )
        return True

    def _clear_stale_standalone_chunks(self, job_id: str) -> None:
        """Before (re-)analyzing a standalone image, clear anything already
        stored for it -- a no-op on a genuine first analysis (nothing to
        clear), but load-bearing on a re-index: without it, a NEW analysis
        producing fewer chunks than the OLD one leaves the excess old
        chunk_index rows untouched by the UPSERT that persists them, stale
        forever. No page-scoping needed here (unlike ExtractionWorker) --
        a standalone image only ever has ONE image_index (0), so a
        whole-job clear is exactly as precise as this gets.
        """
        if self._chunk_store is not None and self._vector_store is not None:
            vector_ids = self._chunk_store.get_vector_ids_by_job(job_id)
            if vector_ids:
                import numpy as np

                self._vector_store.remove(np.asarray(vector_ids, dtype=np.int64))
            self._chunk_store.delete_by_job_id(job_id)
        # chunks_buffer is a required constructor param (always present);
        # vector_buffer is optional, like chunk_store/vector_store above.
        self._chunks_buffer.delete_by_job_id(job_id)
        if self._vector_buffer is not None:
            self._vector_buffer.delete_by_job_id(job_id)

    def _release_parent(self, parent_job_id: str) -> None:
        """Fan-in: release the parent document from the barrier once all its
        images are terminal. Idempotent and race-safe (see
        JobsBuffer.release_parent_if_ready)."""
        if self._jobs.release_parent_if_ready(parent_job_id):
            logger.info("All images done for job %s; released to embedding.", parent_job_id)

    # ── shared ────────────────────────────────────────────────────────────
    def _write_chunks_if_indexable(
        self,
        job_id: str,
        image_index: int,
        page_number: int | None,
        analysis: ImageAnalysis,
    ) -> int:
        """Chunk the VLM's caption + transcription and write the chunks under
        (job_id, image_index). Returns the number of chunks written (0 when the
        image is non-indexable or produced no usable text)."""
        if not analysis.indexable:
            return 0
        text = analysis.searchable_text()
        if not text:
            return 0

        section = f"image {image_index}"
        if page_number is not None:
            section += f", page {page_number}"

        chunks = self._chunker.chunk(text, job_id)
        rows = [
            {
                "job_id": job_id,
                "image_index": image_index,
                "chunk_index": chunk.chunk_index,
                "source_kind": "image",
                "text": chunk.text,
                "start_offset": chunk.start_offset,
                "end_offset": chunk.end_offset,
                "page_number": page_number,
                "section_title": section,
            }
            for chunk in chunks
        ]
        if rows:
            self._chunks_buffer.save_many(rows)
        return len(rows)
