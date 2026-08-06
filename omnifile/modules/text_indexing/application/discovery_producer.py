"""
Discovery producer (pipeline entry / job seeding).

Purpose:
    Bridge file discovery to the pipeline. Wraps the existing File_Discoverer:
    for each accepted file it records basic metadata and enqueues a job so the
    stage workers can pick it up.

Where it fits in the pipeline:
    The *producer* at the head of the pipeline:
        DiscoveryProducer --> JobsBuffer(queued_extract) --> ExtractionWorker --> ...

    Runs on its own thread inside TextIndexingEngine, concurrently with the stage
    workers: because File_Discoverer.discover_path is a generator, jobs are
    enqueued incrementally and the workers start draining them while discovery is
    still walking deeper folders (rather than waiting for a full pre-pass).

Depends on (existing components):
    - discoverer.infrastructure.discoverer.File_Discoverer : yields BasicMetadata
    - buffer.contracts.buffer.IJobQueue                    : JobsBuffer
    - buffer.contracts.buffer.IArtifactBuffer              : MetadataBuffer
    - modules/shared/schemas.py (JobStatus, BasicMetadata)

Called by:
    - text_indexing.application.engine.TextIndexingEngine at the start of a run.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from omnifile.modules.shared.schemas import JobStatus
from omnifile.modules.discoverer.domain.hashing import compute_file_hash

if TYPE_CHECKING:
    from pathlib import Path
    from threading import Event

    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.buffer.contracts.buffer import IArtifactBuffer, IJobQueue
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.shared.schemas import BasicMetadata
    from omnifile.modules.discoverer.infrastructure.discoverer import File_Discoverer
    from omnifile.modules.text_indexing.application.admission import AdmissionGate

logger = logging.getLogger(__name__)

# Files of these extensions are images in their own right (not documents to
# extract text from), so they skip straight to image analysis instead of
# queued_extract. Kept in sync with File_Discoverer's image extensions.
_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "gif", "bmp", "webp", "tiff"}


class DiscoveryProducer:
    """
    Responsibility:
        Turn discovered files into pipeline jobs: persist basic metadata, then
        enqueue a ``queued_extract`` job for each accepted file.

    Collaborators:
        File_Discoverer (source of files + BasicMetadata); MetadataBuffer and
        JobsBuffer (destinations).

    Expected lifecycle:
        Short-lived / on-demand: created and invoked by the TextIndexingEngine on
        a discovery thread for each folder the user asks to index.
    """

    def __init__(
        self,
        discoverer: "File_Discoverer",
        jobs: "IJobQueue",
        metadata_buffer: "IArtifactBuffer",
        metadata_db: "MetadataDB",
        config: "WorkerConfig",
        gate: "AdmissionGate | None" = None,
    ) -> None:
        """
        Purpose: inject collaborators (no work here).
        Inputs: discoverer, jobs, metadata_buffer, metadata_db, config, and the
            admission gate consulted before each enqueue (optional -- absent
            means "always admit", which is what a one-shot CLI run wants).
        Outputs: None.
        Called by: text_indexing.application.engine.TextIndexingEngine.
        """
        self._discoverer = discoverer
        self._jobs = jobs
        self._metadata_buffer = metadata_buffer
        self._metadata_db = metadata_db
        self._config = config
        self._gate = gate

    def seed(
        self,
        path: "Path",
        recursive: bool = True,
        stop_event: "Event | None" = None,
    ) -> int:
        """
        Purpose:
            Discover files under ``path`` and enqueue an indexing job for each,
            streaming: each job is enqueued as it is discovered so workers can
            begin immediately.
        Inputs:
            path: root folder to index.
            recursive: whether to descend into sub-folders.
            stop_event: if set mid-walk, discovery stops early (graceful shutdown).
        Outputs:
            int -- number of jobs enqueued.
        Calls: File_Discoverer, IArtifactBuffer (metadata), IJobQueue.
        Called by: TextIndexingEngine (on the discovery thread).
        """
        enqueued = 0
        for meta in self._discoverer.discover_path(path, recursive):
            if stop_event is not None and stop_event.is_set():
                logger.info("Discovery: stop requested; halting after %d job(s).", enqueued)
                break

            # Hold the walk while paused, rather than racing ahead filling the
            # queue with work nothing is allowed to claim. Re-checks stop_event
            # each tick so a stop while paused is still honoured immediately.
            while self._gate is not None and not self._gate.may_admit():
                if stop_event is not None and stop_event.is_set():
                    logger.info(
                        "Discovery: stop requested while paused; halting after %d job(s).",
                        enqueued,
                    )
                    return enqueued
                self._gate.wait_until_open(self._config.poll_interval_seconds)

            file_path = str(meta.path)

            try:
                job_id = self._job_id_for(meta)
            except Exception:  # pragma: no cover - defensive; unreadable file
                logger.exception("Discovery: could not derive job id for %s", file_path)
                continue

            # De-duplicate against the *permanent* store (by content hash), not the
            # transient jobs buffer: skip if this exact content is already indexed,
            # or already queued in this run. A changed file yields a new job_id, so
            # it is (correctly) re-enqueued rather than skipped by path.
            if self._metadata_db.exists(job_id) or self._jobs.get_by_job_id(job_id):
                continue

            # Enqueue the job FIRST: the metadata_buffer row carries a foreign key
            # to jobs(job_id), so the parent row must exist before we write the
            # child. Standalone images skip text extraction entirely and go
            # straight to image analysis; everything else keeps the documented
            # initial state (queued_extract).
            initial_status = (
                JobStatus.QUEUED_ANALYZE_IMAGE.value
                if meta.extension in _IMAGE_EXTENSIONS
                else JobStatus.QUEUED_EXTRACT.value
            )
            self._jobs.save(
                {
                    "job_id": job_id,
                    "file_path": file_path,
                    "status": initial_status,
                }
            )
            self._metadata_buffer.save(self._basic_row(job_id, meta))
            enqueued += 1

        logger.info("Discovery: enqueued %d new job(s) under %s", enqueued, path)
        return enqueued

    @staticmethod
    def _job_id_for(meta: "BasicMetadata") -> str:
        """Stable per-file id derived from content+size+mtime (see hashing)."""
        return compute_file_hash(meta.path)

    @staticmethod
    def _basic_row(job_id: str, meta: "BasicMetadata") -> dict:
        """Map BasicMetadata onto the metadata_buffer's basic columns."""
        return {
            "job_id": job_id,
            "path": str(meta.path),
            "name": meta.name,
            "extension": meta.extension,
            "size_bytes": meta.size_bytes,
            "created_at_file": meta.created_at.isoformat() if meta.created_at else None,
            "last_modified": meta.last_modified.isoformat() if meta.last_modified else None,
        }
