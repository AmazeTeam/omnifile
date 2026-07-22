"""
Image-analysis stage worker.

Purpose:
    Consumer loop that advances an image through image analysis. Images reach
    this worker from two independent sources:
      - standalone image files, discovered and queued directly in the Jobs
        Buffer (queued_analyze_image), the same way document jobs are;
      - images extracted from inside a document, queued in the
        ExtractedImagesQueue by the extraction stage (not yet wired -- see
        docs/indexing/pipeline/6.image_analysis.md).
    Both sources produce results into the same Image Analysis Buffer, keyed
    by (job_id, image_index), and follow the same claim/fail pattern as the
    text-pipeline stage workers.

Where it fits in the pipeline:
    standalone: queued_analyze_image -> analyzing_image -> queued_embed
    embedded:   queued_analyze_image -> analyzing_image -> done
                (embedded images do not yet drive their parent job's status --
                that fan-in is deferred; see the design doc)

Depends on (existing components -- do not reimplement):
    - buffer.contracts.buffer.IJobQueue          (JobsBuffer): standalone images
    - buffer.contracts.buffer.IImageJobQueue      (ExtractedImagesQueue): embedded images
    - buffer.contracts.buffer.IArtifactBuffer     (ImageAnalysisBuffer)
    - modules/shared/schemas.py (JobStatus, ImageContext)
    - image_analysis.application.analysis_service.AnalysisService

Called by:
    - text_indexing.application.worker_orchestrator.WorkerOrchestrator runs
      run_once() in a dedicated thread loop, exactly like the text stage
      workers.

NOT YET WIRED into build_text_indexing_engine: no concrete analyzers exist
(infrastructure/*.py are empty stubs) and File_Discoverer/DiscoveryProducer do
not route image files here yet. This worker is ready to use once real
analyzers land -- see docs/retrieval.md's sibling doc for the text pipeline
for the wiring pattern to follow.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from omnifile.modules.shared import error_policies as codes
from omnifile.modules.shared.schemas import ImageContext, JobStatus

if TYPE_CHECKING:
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.buffer.contracts.buffer import (
        IArtifactBuffer,
        IImageJobQueue,
        IJobQueue,
    )
    from omnifile.modules.image_analysis.application.analysis_service import AnalysisService

logger = logging.getLogger(__name__)


class ImageAnalysisWorker:
    """
    Responsibility:
        Advance one image (standalone job or extracted image) through
        analysis and record its ImageAnalysisResult.

    Collaborators:
        JobsBuffer (IJobQueue, standalone images); ExtractedImagesQueue
        (IImageJobQueue, embedded images); ImageAnalysisBuffer
        (IArtifactBuffer); AnalysisService.

    Expected lifecycle:
        Long-lived; created by the factory and polled in a thread loop by the
        WorkerOrchestrator until shutdown.
    """

    def __init__(
        self,
        jobs: "IJobQueue",
        extracted_images: "IImageJobQueue",
        image_analysis_buffer: "IArtifactBuffer",
        analysis_service: "AnalysisService",
        config: "WorkerConfig",
    ) -> None:
        self._jobs = jobs
        self._extracted_images = extracted_images
        self._image_analysis_buffer = image_analysis_buffer
        self._analysis_service = analysis_service
        self._config = config

    def run_once(self) -> bool:
        """
        Process exactly one queued image, if one is available: standalone jobs
        are checked first, then extracted images.

        Returns True if an image was claimed and handled (success or recorded
        failure); False if both sources were empty.
        """
        job = self._jobs.claim_next(
            JobStatus.QUEUED_ANALYZE_IMAGE.value, JobStatus.ANALYZING_IMAGE.value
        )
        if job is not None:
            return self._process_standalone(job)

        image_row = self._extracted_images.claim_next(
            JobStatus.QUEUED_ANALYZE_IMAGE.value, JobStatus.ANALYZING_IMAGE.value
        )
        if image_row is not None:
            return self._process_extracted(image_row)

        return False

    def _process_standalone(self, job: dict) -> bool:
        job_id = job["job_id"]
        context = ImageContext(image_path=Path(job["file_path"]))

        try:
            result = self._analysis_service.analyze(context)
            self._image_analysis_buffer.save(
                {"job_id": job_id, "image_index": 0, **_project(result)}
            )
            self._jobs.update_status(
                job_id, JobStatus.QUEUED_EMBED.value, error_code=None, error_msg=None
            )
            logger.info("Analyzed standalone image %s", context.image_path.name)
            return True
        except Exception as exc:  # noqa: BLE001 - record & continue the pipeline
            logger.exception("Image analysis failed for %s", context.image_path)
            self._jobs.update_status(
                job_id,
                JobStatus.FAILED.value,
                error_code=codes.ERR_IMAGE_ANALYSIS_FAILED,
                error_msg=str(exc)[:1000],
            )
            return True

    def _process_extracted(self, image_row: dict) -> bool:
        image_id = image_row["image_id"]
        job_id = image_row["job_id"]

        # Traceability back to the source document: look the parent job's
        # own file_path up in the Jobs Buffer, since the extracted_images row
        # only carries the parent job_id, not its path.
        parent_rows = self._jobs.get_by_job_id(job_id)
        parent_path = Path(parent_rows[0]["file_path"]) if parent_rows else None

        bbox = None
        if image_row.get("bbox_x0") is not None:
            bbox = (
                image_row["bbox_x0"], image_row["bbox_y0"],
                image_row["bbox_x1"], image_row["bbox_y1"],
            )
        context = ImageContext(
            image_path=Path(image_row["image_path"]),
            parent_document=parent_path,
            page_number=image_row.get("page_number"),
            image_index=image_row.get("image_index"),
            bounding_box=bbox,
        )

        try:
            result = self._analysis_service.analyze(context)
            self._image_analysis_buffer.save(
                {
                    "job_id": job_id,
                    "image_index": image_row.get("image_index") or 0,
                    **_project(result),
                }
            )
            self._extracted_images.update_status(
                image_id, JobStatus.DONE.value, error_code=None, error_msg=None
            )
            logger.info("Analyzed extracted image %s (job %s)", image_id, job_id)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.exception("Image analysis failed for extracted image %s", image_id)
            self._extracted_images.update_status(
                image_id,
                JobStatus.FAILED.value,
                error_code=codes.ERR_IMAGE_ANALYSIS_FAILED,
                error_msg=str(exc)[:1000],
            )
            return True


def _project(result) -> dict:
    """Flatten an ImageAnalysisResult onto the image_analysis_buffer columns."""
    return {
        "image_path": str(result.context.image_path),
        "parent_document": str(result.context.parent_document) if result.context.parent_document else None,
        "page_number": result.context.page_number,
        "bounding_box": result.context.bounding_box,
        "image_type": result.image_type.value if result.image_type else None,
        "caption": result.caption,
        "ocr_text": result.ocr_text,
        "detected_objects": result.detected_objects,
        "scene": result.scene,
    }
