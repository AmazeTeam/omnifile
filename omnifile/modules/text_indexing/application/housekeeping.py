"""
Housekeeping worker (maintenance & recovery).

Purpose:
    Periodic maintenance that runs independently of the pipeline stages:
    cleans buffered artifacts of completed jobs, and recovers jobs that are
    stuck (exceeded a stage timeout) or failed, according to the error policy.

Where it fits (docs/indexing/engine/housekeeping.md):
    Part of the Indexing Engine, alongside the pipeline and the worker
    orchestrator. It never processes documents; it keeps the buffers clean and
    returns recoverable jobs to a queued state so stage workers retry. It lives in
    the text_indexing module (business logic), and is driven on a timer by the thin
    apps/scheduler runtime.

Depends on (existing components):
    - buffer.contracts.buffer.IJobQueue        (JobsBuffer): status + retry fields
    - buffer.contracts.buffer.IArtifactBuffer   (Metadata/Chunks/Vector buffers): cleanup
    - modules/shared/schemas.py (JobStatus)
    - modules/shared/error_policies.py (resolve_policy) : retry/kill decision
    - config/scheduler.py (SchedulerConfig)

Called by:
    - apps/scheduler/main.py (the thin scheduler loop), via HousekeepingWorker.sweep().
    - text_indexing.application.engine.TextIndexingEngine.start(), via the
      module-level reclaim_stuck_jobs() / reclaim_stuck_images() /
      release_ready_parents() -- so a stopped-and-resumed run recovers
      immediately (text AND image pipeline) without needing the scheduler
      running at all.
"""
from __future__ import annotations

import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from omnifile.modules.shared.error_policies import ErrorStage, resolve_policy
from omnifile.modules.shared.schemas import JobStatus

if TYPE_CHECKING:
    from omnifile.config.scheduler import SchedulerConfig
    from omnifile.modules.buffer.contracts.buffer import (
        ExtractedImagesQueue,
        IArtifactBuffer,
        IJobQueue,
    )

logger = logging.getLogger(__name__)

# Which '*-ing' status maps to which 'queued_*' status when a job is recovered,
# and which config timeout governs it. ANALYZING_IMAGE here is a *standalone*
# image job; the parent-document barrier state ANALYZING_IMAGES is handled
# separately (it is released, not re-queued -- see _release_ready_parents).
_STUCK_TRANSITIONS = {
    JobStatus.EXTRACTING: (JobStatus.QUEUED_EXTRACT, "extract_timeout_s"),
    JobStatus.ANALYZING_IMAGE: (JobStatus.QUEUED_ANALYZE_IMAGE, "image_analysis_timeout_s"),
    JobStatus.EMBEDDING: (JobStatus.QUEUED_EMBED, "embed_timeout_s"),
    JobStatus.STORING: (JobStatus.QUEUED_STORE, "store_timeout_s"),
}

# Which 'queued_*' status a failed job returns to, keyed by the error's stage.
_STAGE_REQUEUE = {
    ErrorStage.EXTRACTION: JobStatus.QUEUED_EXTRACT,
    ErrorStage.IMAGE_ANALYSIS: JobStatus.QUEUED_ANALYZE_IMAGE,
    ErrorStage.EMBEDDING: JobStatus.QUEUED_EMBED,
    ErrorStage.STORAGE: JobStatus.QUEUED_STORE,
    ErrorStage.DISCOVERY: JobStatus.QUEUED_EXTRACT,
    ErrorStage.LICENSING: JobStatus.QUEUED_EMBED,
}


def _age_seconds(iso_timestamp: str | None) -> float:
    """Seconds elapsed since an ISO-8601 ``updated_at`` string (0 if unparseable)."""
    if not iso_timestamp:
        return 0.0
    try:
        parsed = datetime.fromisoformat(iso_timestamp)
    except (TypeError, ValueError):
        return 0.0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - parsed).total_seconds()


def _iso_in(seconds: float) -> str:
    """ISO-8601 timestamp ``seconds`` in the future (used for retry_after).

    JobsBuffer.claim_next skips a job while ``retry_after`` is still in the
    future, comparing ISO strings lexicographically -- valid because they share
    the same UTC format.
    """
    from datetime import timedelta

    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def _reclaim(jobs: "IJobQueue", ing_status: JobStatus, queued_status: JobStatus, min_age_seconds: float) -> int:
    """Reset every job in ``ing_status`` older than ``min_age_seconds`` back to
    ``queued_status``. Shared primitive behind both the scheduled sweep (real
    per-stage timeouts, so a legitimately slow job isn't yanked mid-flight)
    and ``reclaim_stuck_jobs`` below (min_age_seconds=0, immediate)."""
    recovered = 0
    for job in jobs.list_by_status(ing_status.value):
        if _age_seconds(job.get("updated_at")) < min_age_seconds:
            continue
        job_id = job["job_id"]
        jobs.update_status(job_id, queued_status.value)
        recovered += 1
        logger.warning("Reclaimed stuck job %s (%s -> %s)", job_id, ing_status.value, queued_status.value)
    return recovered


def reclaim_stuck_jobs(jobs: "IJobQueue") -> int:
    """Reset every job in a ``*-ing`` state back to its ``queued_*`` state,
    unconditionally (no age check).

    Meant to be called once, right before a fresh TextIndexingEngine run
    starts (see engine.py). A job can only be genuinely ``extracting`` /
    ``embedding`` / ``storing`` while a worker thread from a *currently
    running* engine holds it -- so if we're only now starting an engine
    (start() already refuses to run if one is live), any job still sitting in
    one of those states is necessarily left over from a previous process that
    stopped or was killed mid-stage, not something to wait out on a timeout.
    This is what makes "stop the app, come back later, click Index again"
    resume exactly where it left off, with no separate scheduler process
    required.

    Returns the number of jobs reclaimed.
    """
    return sum(
        _reclaim(jobs, ing_status, queued_status, min_age_seconds=0.0)
        for ing_status, (queued_status, _timeout_attr) in _STUCK_TRANSITIONS.items()
    )


def reclaim_stuck_images(extracted_images: "ExtractedImagesQueue") -> int:
    """Reset every extracted-image row stuck in 'analyzing_image' back to
    'queued_analyze_image', unconditionally (no age check).

    The image-pipeline half of ``reclaim_stuck_jobs``'s reasoning: a row can
    only be 'analyzing_image' while an ImageWorker thread from a *currently
    running* engine holds it, so at a fresh engine start() any row still there
    is orphaned by a previous process that died mid-analysis -- not something
    to wait out on the scheduler's timeout (which may not even be running).
    Meant to be called once, right before a fresh TextIndexingEngine run
    starts (see engine.py).

    Returns the number of image rows reclaimed.
    """
    recovered = 0
    for row in extracted_images.list_by_status(JobStatus.ANALYZING_IMAGE.value):
        extracted_images.update_status(row["image_id"], JobStatus.QUEUED_ANALYZE_IMAGE.value)
        recovered += 1
        logger.warning(
            "Reclaimed stuck image %s (job %s, %s -> %s)",
            row["image_id"], row["job_id"],
            JobStatus.ANALYZING_IMAGE.value, JobStatus.QUEUED_ANALYZE_IMAGE.value,
        )
    return recovered


def release_ready_parents(jobs: "IJobQueue") -> int:
    """Release every document parked at ANALYZING_IMAGES whose images had
    already all reached a terminal state before a previous process died (see
    JobsBuffer.release_parent_if_ready).

    Normally the ImageWorker that finishes an image's *last* sibling performs
    this release itself. This covers the narrow window where a process died
    after that last image finished but before the release check ran -- without
    this, such a document would sit at the barrier forever unless a
    HousekeepingWorker sweep happened to be running. Meant to be called once,
    right before a fresh TextIndexingEngine run starts (see engine.py).

    Returns the number of documents released.
    """
    released = 0
    for job in jobs.list_by_status(JobStatus.ANALYZING_IMAGES.value):
        if jobs.release_parent_if_ready(job["job_id"]):
            released += 1
    return released


class HousekeepingWorker:
    """
    Responsibility:
        One maintenance pass: (1) delete buffered artifacts of jobs that are
        ``done``; (2) handle stuck jobs (timed-out ``*-ing`` states); (3) handle
        ``failed`` jobs per their error policy (retry with backoff, or kill).

    Collaborators:
        JobsBuffer (IJobQueue); the three artifact buffers (IArtifactBuffer);
        error_policies.resolve_policy; SchedulerConfig.

    Expected lifecycle:
        Long-lived; created by the scheduler runtime and its ``sweep`` invoked on
        a timer.
    """

    def __init__(
        self,
        jobs: "IJobQueue",
        metadata_buffer: "IArtifactBuffer",
        chunks_buffer: "IArtifactBuffer",
        vector_buffer: "IArtifactBuffer",
        config: "SchedulerConfig",
        extracted_images: "ExtractedImagesQueue | None" = None,
        image_scratch_dir: str = "data/images",
    ) -> None:
        """
        Purpose: inject collaborators (no work here).
        Inputs: jobs, the three artifact buffers, config, and (for the image
            pipeline) the extracted-images queue + the scratch dir images live in.
        Outputs: None.
        Called by: apps/scheduler/main.py.
        """
        self._jobs = jobs
        self._metadata_buffer = metadata_buffer
        self._chunks_buffer = chunks_buffer
        self._vector_buffer = vector_buffer
        self._config = config
        self._extracted_images = extracted_images
        self._image_scratch_dir = Path(image_scratch_dir)

    def sweep(self) -> None:
        """
        Run one full maintenance pass: clean up finished jobs, recover stuck
        jobs/images, release documents whose images have all finished, and
        retry/kill failed jobs per their error policy. Never touches a job that
        is legitimately mid-flight (within its stage timeout).
        """
        self._cleanup_done()
        self._recover_stuck()
        self._recover_stuck_images()
        self._release_ready_parents()
        self._handle_failed()

    # 1. CLEANUP -----------------------------------------------------------
    def _cleanup_done(self) -> None:
        """Delete 'done' jobs and their buffered artifacts past the retention window.

        The permanent record now lives in the durable metadata store (and dedup
        consults it), so the transient jobs row no longer needs to be kept. Both
        the artifact buffers and the jobs row are released, keeping the queue table
        bounded to in-flight and recently-finished work.
        """
        retention = self._config.done_retention_seconds
        for job in self._jobs.list_by_status(JobStatus.DONE.value):
            if _age_seconds(job.get("updated_at")) < retention:
                continue
            job_id = job["job_id"]
            self._metadata_buffer.delete_by_job_id(job_id)
            self._chunks_buffer.delete_by_job_id(job_id)
            self._vector_buffer.delete_by_job_id(job_id)
            # extracted_images rows cascade-delete with the jobs row, but the
            # scratch image files on disk do not -- remove them explicitly.
            if self._extracted_images is not None:
                self._extracted_images.delete_by_job_id(job_id)
            self._purge_scratch_images(job_id)
            self._jobs.delete_by_job_id(job_id)
            logger.info("Housekeeping: pruned done job %s", job_id)

    def _purge_scratch_images(self, job_id: str) -> None:
        """Delete a job's scratch image directory (best-effort)."""
        job_dir = self._image_scratch_dir / job_id
        if job_dir.exists():
            shutil.rmtree(job_dir, ignore_errors=True)

    # 2. STUCK -------------------------------------------------------------
    def _recover_stuck(self) -> None:
        """Reset jobs stuck in a '*-ing' state past their stage timeout."""
        for ing_status, (queued_status, timeout_attr) in _STUCK_TRANSITIONS.items():
            timeout = getattr(self._config, timeout_attr)
            _reclaim(self._jobs, ing_status, queued_status, timeout)

    # 3. FAILED ------------------------------------------------------------
    def _handle_failed(self) -> None:
        """Re-queue retryable failures with backoff; leave the rest failed."""
        for job in self._jobs.list_by_status(JobStatus.FAILED.value):
            job_id = job["job_id"]
            policy = resolve_policy(job.get("error_code"))
            retry_count = int(job.get("retry_count") or 0)

            if not policy.is_retryable or retry_count >= policy.max_retries:
                if policy.severity.value in ("warn", "alert"):
                    logger.warning(
                        "Housekeeping: job %s permanently failed (%s, severity=%s)",
                        job_id,
                        job.get("error_code"),
                        policy.severity.value,
                    )
                continue

            queued_status = _STAGE_REQUEUE.get(policy.stage, JobStatus.QUEUED_EXTRACT)
            retry_after = _iso_in(policy.retry_after_seconds)
            self._jobs.update_status(
                job_id,
                queued_status.value,
                retry_count=retry_count + 1,
                retry_after=retry_after,
                error_code=None,
                error_msg=None,
            )
            logger.info(
                "Housekeeping: re-queued failed job %s to %s (attempt %d, after %ss)",
                job_id,
                queued_status.value,
                retry_count + 1,
                policy.retry_after_seconds,
            )

    # 4. STUCK EMBEDDED IMAGES ---------------------------------------------
    def _recover_stuck_images(self) -> None:
        """Reset extracted-image rows stuck mid-analysis past the timeout.

        Only *stuck* (still non-terminal) rows are recovered; a row that is
        still non-terminal means its parent is still parked at the barrier, so
        re-queuing it is safe. Terminally FAILED image rows are intentionally
        left alone -- re-running one after its parent moved on would violate the
        atomic-store guarantee (see image_worker docstring).
        """
        if self._extracted_images is None:
            return
        timeout = self._config.image_analysis_timeout_s
        for row in self._extracted_images.list_by_status(JobStatus.ANALYZING_IMAGE.value):
            if _age_seconds(row.get("updated_at")) < timeout:
                continue
            self._extracted_images.update_status(
                row["image_id"], JobStatus.QUEUED_ANALYZE_IMAGE.value
            )
            logger.warning(
                "Housekeeping: recovered stuck image %s (job %s)",
                row["image_id"], row["job_id"],
            )

    # 5. BARRIER RELEASE BACKSTOP ------------------------------------------
    def _release_ready_parents(self) -> None:
        """Release any document parked in 'analyzing_images' whose images are all
        terminal. The finishing image worker normally does this; this is the
        backstop for a release missed to a crash between the last image
        finishing and the release call."""
        for job in self._jobs.list_by_status(JobStatus.ANALYZING_IMAGES.value):
            if self._jobs.release_parent_if_ready(job["job_id"]):
                logger.info(
                    "Housekeeping: released job %s from image barrier.", job["job_id"]
                )
