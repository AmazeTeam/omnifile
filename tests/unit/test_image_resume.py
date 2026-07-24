"""Unit tests for the image-pipeline resume helpers called by
TextIndexingEngine.start() (see engine.py's "Resume" docstring section):
reclaim_stuck_images (orphaned mid-analysis rows) and release_ready_parents
(a barrier-parked document whose images had already all finished). Pure logic
against in-memory fakes -- no database.
"""
from __future__ import annotations

from omnifile.modules.shared.schemas import JobStatus
from omnifile.modules.text_indexing.application.housekeeping import (
    reclaim_stuck_images,
    release_ready_parents,
)


class FakeExtractedImages:
    def __init__(self, rows: dict[str, dict]) -> None:
        self.rows = rows  # image_id -> {"job_id": ..., "status": ...}

    def list_by_status(self, status):
        return [dict(image_id=k, **v) for k, v in self.rows.items() if v["status"] == status]

    def update_status(self, image_id, status, **kw):
        self.rows[image_id]["status"] = status


class FakeJobs:
    def __init__(self, jobs: dict[str, dict], extracted_images: FakeExtractedImages) -> None:
        self.jobs = jobs  # job_id -> {"status": ...}
        self._images = extracted_images

    def list_by_status(self, status):
        return [dict(job_id=k, **v) for k, v in self.jobs.items() if v["status"] == status]

    def release_parent_if_ready(
        self, job_id,
        from_status=JobStatus.ANALYZING_IMAGES.value,
        to_status=JobStatus.QUEUED_EMBED.value,
    ):
        job = self.jobs.get(job_id)
        if not job or job["status"] != from_status:
            return False
        unfinished = any(
            r["job_id"] == job_id and r["status"] not in (JobStatus.DONE.value, JobStatus.FAILED.value)
            for r in self._images.rows.values()
        )
        if unfinished:
            return False
        job["status"] = to_status
        return True


def test_reclaim_stuck_images_resets_analyzing_rows_to_queued():
    images = FakeExtractedImages({
        "img1": {"job_id": "doc1", "status": JobStatus.ANALYZING_IMAGE.value},
        "img2": {"job_id": "doc1", "status": JobStatus.QUEUED_ANALYZE_IMAGE.value},
        "img3": {"job_id": "doc2", "status": JobStatus.DONE.value},
    })
    recovered = reclaim_stuck_images(images)
    assert recovered == 1
    assert images.rows["img1"]["status"] == JobStatus.QUEUED_ANALYZE_IMAGE.value
    assert images.rows["img2"]["status"] == JobStatus.QUEUED_ANALYZE_IMAGE.value  # already queued
    assert images.rows["img3"]["status"] == JobStatus.DONE.value  # untouched, terminal


def test_release_ready_parents_releases_fully_resolved_documents():
    images = FakeExtractedImages({
        "img1": {"job_id": "doc1", "status": JobStatus.DONE.value},
        "img2": {"job_id": "doc1", "status": JobStatus.FAILED.value},
    })
    jobs = FakeJobs({"doc1": {"status": JobStatus.ANALYZING_IMAGES.value}}, images)

    released = release_ready_parents(jobs)

    assert released == 1
    assert jobs.jobs["doc1"]["status"] == JobStatus.QUEUED_EMBED.value


def test_release_ready_parents_leaves_documents_with_unfinished_images():
    images = FakeExtractedImages({
        "img1": {"job_id": "doc1", "status": JobStatus.QUEUED_ANALYZE_IMAGE.value},
    })
    jobs = FakeJobs({"doc1": {"status": JobStatus.ANALYZING_IMAGES.value}}, images)

    released = release_ready_parents(jobs)

    assert released == 0
    assert jobs.jobs["doc1"]["status"] == JobStatus.ANALYZING_IMAGES.value


def test_reclaim_then_release_handles_the_process_died_mid_analysis_scenario():
    """The exact gap this fix closes: a process died right after one image
    finished (DONE) but while a sibling was still mid-analysis (orphaned at
    ANALYZING_IMAGE). On resume, the orphan is reclaimed to queued -- and
    because it isn't terminal yet, the parent correctly stays parked rather
    than being released prematurely."""
    images = FakeExtractedImages({
        "img1": {"job_id": "doc1", "status": JobStatus.DONE.value},
        "img2": {"job_id": "doc1", "status": JobStatus.ANALYZING_IMAGE.value},
    })
    jobs = FakeJobs({"doc1": {"status": JobStatus.ANALYZING_IMAGES.value}}, images)

    reclaim_stuck_images(images)
    released = release_ready_parents(jobs)

    assert images.rows["img2"]["status"] == JobStatus.QUEUED_ANALYZE_IMAGE.value
    assert released == 0
    assert jobs.jobs["doc1"]["status"] == JobStatus.ANALYZING_IMAGES.value


def test_release_ready_parents_ignores_jobs_not_at_the_barrier():
    images = FakeExtractedImages({})
    jobs = FakeJobs({"doc1": {"status": JobStatus.QUEUED_EMBED.value}}, images)

    assert release_ready_parents(jobs) == 0
    assert jobs.jobs["doc1"]["status"] == JobStatus.QUEUED_EMBED.value
