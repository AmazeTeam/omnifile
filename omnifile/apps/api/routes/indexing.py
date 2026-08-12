"""Library's backend surface: start/poll/remove.

No first-class "source" concept here -- per the approved Library UX & IA
discovery, that's a frontend-only v1 concept (a local, swappable list of
folders). The backend only knows about one global indexing run and a flat,
permanent file index; this module doesn't invent anything beyond that.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from omnifile.apps.api.dependencies import (
    get_chunk_store,
    get_image_queue,
    get_indexing_engine,
    get_jobs_queue,
    get_metadata_db,
    get_vector_store,
    get_worker_config,
)
from omnifile.modules.discoverer.domain.hashing import normalize_path
from omnifile.modules.shared.schemas import JobStatus

if TYPE_CHECKING:
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.buffer.contracts.buffer import IImageJobQueue, IJobQueue
    from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.storage.contracts.vector_store import IVectorStore
    from omnifile.modules.text_indexing.contracts.engine import ITextIndexingEngine

logger = logging.getLogger(__name__)

router = APIRouter()


class IndexRequest(BaseModel):
    path: str


class FailedFileOut(BaseModel):
    path: str
    errorCode: str | None = None
    errorMessage: str | None = None


class PartialFileOut(BaseModel):
    """A document that finished indexing but lost some of its images.

    The fan-in barrier releases a parent once every image reaches a terminal
    state -- including permanently failed (FR-7.7) -- so such a document is
    "done" and indistinguishable from a complete one without this. Its text is
    searchable; the content of the failed images is not.
    """

    path: str
    totalImages: int
    failedImages: int
    errorMessage: str | None = None


class IndexStatusOut(BaseModel):
    counts: dict[str, int]
    enqueued: int
    discoveryDone: bool
    active: bool
    # Real per-file detail, not just the aggregate count already in `counts`
    # -- Library's file-level failure view reads this directly.
    failedFiles: list[FailedFileOut]
    # Vision-model calls used/allowed in this run. Surfaced so a run that
    # hit the ceiling is distinguishable from documents that simply had no
    # images -- otherwise 'some images are missing captions' looks like a
    # bug rather than a budget.
    vlmCallsUsed: int = 0
    vlmCallsLimit: int = 0
    # Files in the PERMANENT store. `counts` cannot answer "is there anything
    # to search?" -- it reads the transient jobs buffer, which housekeeping
    # prunes once a job's retention window elapses, so a fully-indexed corpus
    # reports counts={} forever after. Search/Ask/Library gated their "nothing
    # indexed yet" empty state on client-side state alone for exactly this
    # reason, and told users with a populated index that it was empty.
    indexedFiles: int = 0
    # What the pipeline is working on right now, so progress can name a file
    # and a stage instead of only moving a bar.
    currentFile: str | None = None
    currentStage: str | None = None
    # Documents that completed WITH failed images -- see PartialFileOut.
    partialFiles: list[PartialFileOut] = []
    # Admission is closed: nothing new is being claimed. Independent of
    # `active`, which reports whether work is still in flight -- a run that has
    # just been paused is both paused and briefly still active while its
    # in-flight jobs finish.
    paused: bool = False


class IndexingConfigOut(BaseModel):
    """The pipeline knobs a user may tune, with their bounds.

    Bounds ship with the values so the client has one source of truth for both
    -- a UI that hardcodes its own ranges drifts from the server the first time
    one changes.
    """

    extractWorkers: int
    imageAnalysisWorkers: int
    embedWorkers: int
    storeWorkers: int
    embedBatchSize: int
    pollIntervalSeconds: float
    # Informational: changing the embedding model invalidates every stored
    # vector, so it is reported but never settable (FR-13.8).
    embeddingModel: str
    maxWorkersPerStage: int = 16
    maxEmbedBatchSize: int = 512


class IndexingConfigIn(BaseModel):
    extractWorkers: int | None = None
    imageAnalysisWorkers: int | None = None
    embedWorkers: int | None = None
    storeWorkers: int | None = None
    embedBatchSize: int | None = None
    pollIntervalSeconds: float | None = None


class RemoveResult(BaseModel):
    deletedCount: int
    # Whether an active indexing run actually had to be cancelled to do this.
    # The caller can't reliably predict it: the frontend's per-source
    # "indexing" health is derived from has_active_jobs(), which is global
    # rather than path-scoped, so it can read "done" while jobs under this
    # specific folder are still in flight. Reporting what really happened
    # lets the UI tell the truth instead of guessing.
    cancelled: bool = False


@router.post("/index", status_code=202)
def start_index(
    payload: IndexRequest,
    engine: "ITextIndexingEngine" = Depends(get_indexing_engine),
    jobs_queue: "IJobQueue" = Depends(get_jobs_queue),
    metadata_db: "MetadataDB" = Depends(get_metadata_db),
    image_queue: "IImageJobQueue" = Depends(get_image_queue),
) -> IndexStatusOut:
    if engine.status()["active"]:
        raise HTTPException(status_code=409, detail="An indexing run is already active.")

    # start()/stop() are meant to be reused across runs (see the engine's own
    # docstring), but nothing else in this process calls stop() after a run
    # drains -- the worker threads just idle. Without this, the *second*
    # index request ever made always raises ("WorkerOrchestrator already
    # started"), regardless of whether the first run finished. stop() is a
    # safe no-op if nothing is running.
    engine.stop()
    try:
        engine.start(Path(payload.path))
    except RuntimeError as exc:
        # The engine can only run one pass at a time -- Library's queue lives
        # entirely on the frontend (see use-library.ts); this 409 is what it
        # waits on before starting the next queued folder.
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _status_out(engine, jobs_queue, metadata_db, image_queue)


@router.get("/index/status")
def index_status(
    engine: "ITextIndexingEngine" = Depends(get_indexing_engine),
    jobs_queue: "IJobQueue" = Depends(get_jobs_queue),
    metadata_db: "MetadataDB" = Depends(get_metadata_db),
    image_queue: "IImageJobQueue" = Depends(get_image_queue),
) -> IndexStatusOut:
    return _status_out(engine, jobs_queue, metadata_db, image_queue)


@router.post("/index/pause")
def pause_index(
    engine: "ITextIndexingEngine" = Depends(get_indexing_engine),
    jobs_queue: "IJobQueue" = Depends(get_jobs_queue),
    metadata_db: "MetadataDB" = Depends(get_metadata_db),
    image_queue: "IImageJobQueue" = Depends(get_image_queue),
) -> IndexStatusOut:
    """Stop admitting new work. Anything in flight finishes first.

    Deliberately NOT engine.stop(): job state is untouched and the threads stay
    alive, so resuming is instant and needs no recovery pass. Valid with no run
    active -- the gate stays closed, so a run started while paused waits.
    """
    engine.pause()
    return _status_out(engine, jobs_queue, metadata_db, image_queue)


@router.post("/index/resume")
def resume_index(
    engine: "ITextIndexingEngine" = Depends(get_indexing_engine),
    jobs_queue: "IJobQueue" = Depends(get_jobs_queue),
    metadata_db: "MetadataDB" = Depends(get_metadata_db),
    image_queue: "IImageJobQueue" = Depends(get_image_queue),
) -> IndexStatusOut:
    engine.resume()
    return _status_out(engine, jobs_queue, metadata_db, image_queue)


@router.get("/index/config")
def get_indexing_config(
    worker_config: "WorkerConfig" = Depends(get_worker_config),
) -> IndexingConfigOut:
    return _config_out(worker_config)


@router.put("/index/config")
def update_indexing_config(
    payload: IndexingConfigIn,
    engine: "ITextIndexingEngine" = Depends(get_indexing_engine),
    worker_config: "WorkerConfig" = Depends(get_worker_config),
) -> IndexingConfigOut:
    """Update the pipeline knobs, applied to the NEXT run.

    Thread counts are fixed when the orchestrator spins up its threads, so
    changing them mid-run would silently do nothing. Rather than pretend
    otherwise, the values are stored on the shared WorkerConfig and take effect
    the next time an engine is built -- which the response makes visible, and
    which is why the UI labels this "applies to the next run" instead of
    implying a live change.
    """
    if engine.status()["active"]:
        raise HTTPException(
            status_code=409,
            detail="Indexing is running. Pause or wait for it to finish before changing settings.",
        )

    for field_name, attr, lo, hi in (
        ("extractWorkers", "extract_workers", 1, 16),
        ("imageAnalysisWorkers", "image_analysis_workers", 1, 16),
        ("embedWorkers", "embed_workers", 1, 16),
        ("storeWorkers", "store_workers", 1, 16),
        ("embedBatchSize", "embed_batch_size", 1, 512),
    ):
        value = getattr(payload, field_name)
        if value is None:
            continue
        if not (lo <= int(value) <= hi):
            raise HTTPException(
                status_code=422, detail=f"{field_name} must be between {lo} and {hi}."
            )
        setattr(worker_config, attr, int(value))

    if payload.pollIntervalSeconds is not None:
        if not (0.1 <= float(payload.pollIntervalSeconds) <= 60.0):
            raise HTTPException(
                status_code=422, detail="pollIntervalSeconds must be between 0.1 and 60."
            )
        worker_config.poll_interval_seconds = float(payload.pollIntervalSeconds)

    logger.info(
        "Indexing config updated (applies to the next run): "
        "extract=%d image=%d embed=%d store=%d batch=%d poll=%.2fs",
        worker_config.extract_workers,
        worker_config.image_analysis_workers,
        worker_config.embed_workers,
        worker_config.store_workers,
        worker_config.embed_batch_size,
        worker_config.poll_interval_seconds,
    )
    return _config_out(worker_config)


def _config_out(worker_config: "WorkerConfig") -> IndexingConfigOut:
    return IndexingConfigOut(
        extractWorkers=worker_config.extract_workers,
        imageAnalysisWorkers=worker_config.image_analysis_workers,
        embedWorkers=worker_config.embed_workers,
        storeWorkers=worker_config.store_workers,
        embedBatchSize=worker_config.embed_batch_size,
        pollIntervalSeconds=worker_config.poll_interval_seconds,
        embeddingModel=worker_config.embedding_model_name,
    )


_TERMINAL_STATUSES = {JobStatus.DONE.value, JobStatus.FAILED.value}


class DocumentCountsRequest(BaseModel):
    paths: list[str]


class DocumentCountsOut(BaseModel):
    counts: dict[str, int]


@router.post("/index/document-counts", response_model=DocumentCountsOut)
def document_counts(
    payload: DocumentCountsRequest,
    metadata_db: "MetadataDB" = Depends(get_metadata_db),
) -> DocumentCountsOut:
    """How many indexed documents live under each requested folder.

    Library needs a *per folder* number. The only correct source is the
    permanent `metadata` table: `/index/status`'s `counts` is one global tally
    of the transient jobs buffer, so using it gave every folder the same
    running total (the cumulative 6 / 9 / 21 bug) and dropped to zero once
    housekeeping pruned the buffer.

    A POST because the request carries a list of absolute filesystem paths.
    Those are user data -- putting them in a query string would write the
    user's directory layout into logs and browser history.

    Deliberately its own endpoint rather than a field on `/index/status`: that
    one is polled every couple of seconds by two hooks against a 10-connection
    pool, and this answer changes only when indexing finishes or a folder is
    added or removed.
    """
    paths = [_normalized_prefix(p) for p in payload.paths]
    counts = metadata_db.count_by_path_prefixes(paths)
    # Keyed by what the caller sent, not by the normalized form, so the client
    # can look the answer up with the string it already holds.
    return DocumentCountsOut(
        counts={
            original: counts.get(normalized, 0)
            for original, normalized in zip(payload.paths, paths)
        }
    )


def _normalized_prefix(path: str) -> str:
    """A folder path in the same shape discovery stored its files under.

    Reuses discovery's own `normalize_path` rather than re-deriving the rules:
    it is the function that produced the `path_normalized` column this prefix
    is compared against, and two independent normalizers would drift the first
    time either changed.

    `resolve()` first, so "C:/Docs" and "C:\\Docs" agree on the separator. The
    trailing separator is added last and matters on its own: without it, the
    folder "…/Reports" would also count every file under a sibling
    "…/Reports-2024".
    """
    resolved = normalize_path(Path(path).resolve())
    return resolved if resolved.endswith(os.sep.lower()) else resolved + os.sep


@router.delete("/index")
def remove_folder(
    path: str,
    cancel: bool = False,
    engine: "ITextIndexingEngine" = Depends(get_indexing_engine),
    metadata_db: "MetadataDB" = Depends(get_metadata_db),
    chunk_store: "ChunkStore" = Depends(get_chunk_store),
    jobs_queue: "IJobQueue" = Depends(get_jobs_queue),
    vector_store: "IVectorStore" = Depends(get_vector_store),
) -> RemoveResult:
    # A worker thread can be holding a job under this path right now -- an
    # ImageWorker mid-VLM-call, about to write chunks once it returns.
    # Deleting the jobs row out from under it doesn't stop the thread; it
    # just makes chunks_buffer.save_many's job_id foreign key violate a
    # moment later (confirmed live: chunks_buffer_job_id_fkey). So when
    # anything under this path is still mid-pipeline, either refuse (default)
    # or actually cancel first (cancel=True) -- never delete out from under
    # a live worker.
    in_flight = [
        row
        for row in jobs_queue.list_by_path_prefix(path)
        if row.get("status") not in _TERMINAL_STATUSES
    ]
    if in_flight and not cancel:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{len(in_flight)} file(s) under this folder are still being "
                "indexed. Wait for indexing to finish before removing it."
            ),
        )
    if in_flight and cancel:
        # engine.stop() is a REAL drain, not just a signal: WorkerOrchestrator
        # .stop() sets its stop flag, then joins every worker thread, and a
        # thread's loop only checks that flag *between* run_once() calls --
        # so join() blocks until whatever run_once() call is currently in
        # flight (e.g. a VLM call for this exact folder) actually finishes
        # and returns. Discovery is halted and joined the same way. By the
        # time stop() returns, nothing is claimed and nothing is writing --
        # the deletion below (which re-queries job state fresh) is race-free.
        # This backend only ever runs one indexing pass at a time (Library's
        # queue lives entirely on the frontend), so stopping the whole
        # engine to cancel "the" active run is exactly as scoped as it needs
        # to be -- there is no *other* run to disturb.
        logger.info(
            "Cancelling active indexing to remove %s (%d in-flight job(s)).",
            path, len(in_flight),
        )
        engine.stop()
    cancelled = bool(in_flight and cancel)

    # Two different sets of job_ids, and both matter: a job that reached
    # "done" has real metadata/chunks/vectors to clean up (found via
    # MetadataDB, the permanent store). A job that FAILED never reaches
    # permanent storage at all -- it errors out before the storage stage --
    # so it's invisible to that lookup entirely. Verified live: without
    # this second pass, a failed job's row survived "removing" its folder
    # and kept showing up in every future failure list forever.
    done_job_ids = metadata_db.list_job_ids_by_path_prefix(path)
    for job_id in done_job_ids:
        # Full cleanup, all four stores that hold a copy of this job's data --
        # vectors included. get_vector_ids_by_job exists specifically for
        # this (see its docstring); nothing was calling it before this pass.
        vector_ids = chunk_store.get_vector_ids_by_job(job_id)
        if vector_ids:
            vector_store.remove(_np_int64(vector_ids))
        chunk_store.delete_by_job_id(job_id)
        metadata_db.delete_by_job_id(job_id)

    all_job_ids = {row["job_id"] for row in jobs_queue.list_by_path_prefix(path)} | set(
        done_job_ids
    )
    for job_id in all_job_ids:
        # Clears the transient jobs buffer for every job under this path --
        # done, failed, or (rare) still mid-pipeline. Discovery's dedup
        # checks this table too (discovery_producer.py), not just permanent
        # metadata, so skipping any of these would block a clean re-add.
        jobs_queue.delete_by_job_id(job_id)

    logger.info(
        "Removed %d indexed file(s) and %d job record(s) under %s, including vectors%s.",
        len(done_job_ids),
        len(all_job_ids),
        path,
        " (cancelled an active run first)" if cancelled else "",
    )
    return RemoveResult(deletedCount=len(done_job_ids), cancelled=cancelled)


def _np_int64(ids: list[int]):
    import numpy as np

    return np.asarray(ids, dtype=np.int64)


# Ordered by pipeline position, so the stage reported to the user is the
# furthest-along thing actually in flight rather than whichever status a dict
# happened to yield first.
_ACTIVE_STAGES: tuple[tuple[str, str], ...] = (
    (JobStatus.STORING.value, "Storing"),
    (JobStatus.EMBEDDING.value, "Embedding"),
    (JobStatus.ANALYZING_IMAGES.value, "Analyzing images"),
    (JobStatus.EXTRACTING.value, "Extracting text"),
)


def _current_work(
    jobs_queue: "IJobQueue", counts: dict[str, int]
) -> tuple[str | None, str | None]:
    """The file and human-readable stage currently in flight, if any.

    Driven by the status counts already fetched, so at most ONE extra query is
    issued (for the stage that actually has rows) rather than one per stage on
    every poll.
    """
    for status_value, label in _ACTIVE_STAGES:
        if counts.get(status_value):
            rows = jobs_queue.list_by_status(status_value)
            if rows:
                return rows[0].get("file_path"), label
    return None, None


def _partial_files(
    jobs_queue: "IJobQueue", image_queue: "IImageJobQueue"
) -> list[PartialFileOut]:
    """Documents that completed despite one or more images failing analysis.

    Grouped by parent job so the UI can say "18 of 19 images indexed" rather
    than listing anonymous image rows. Silent when housekeeping has already
    pruned a completed job's image rows -- that is the retention window doing
    its job, not a document to warn about twice.
    """
    failed_images = image_queue.list_by_status(JobStatus.FAILED.value)
    if not failed_images:
        return []

    by_job: dict[str, list[dict]] = {}
    for row in failed_images:
        by_job.setdefault(row["job_id"], []).append(row)

    # Three fixed queries, not one per affected job: this runs on /index/status,
    # which the UI polls every couple of seconds, and the per-job version was
    # an N+1 that exhausted the shared connection pool (max_size=10) under
    # normal polling once a few documents had failed images.
    job_ids = list(by_job)
    jobs_by_id = {
        row["job_id"]: row for row in jobs_queue.get_many(job_ids) if "job_id" in row
    }
    totals = image_queue.counts_by_job(job_ids)

    out: list[PartialFileOut] = []
    for job_id, rows in by_job.items():
        job_row = jobs_by_id.get(job_id)
        if job_row is None or job_row.get("status") != JobStatus.DONE.value:
            # Still in flight, or the whole job failed -- either way it is not
            # a *partial* success, and failedFiles already covers the latter.
            continue
        out.append(
            PartialFileOut(
                path=job_row.get("file_path", ""),
                totalImages=totals.get(job_id, len(rows)),
                failedImages=len(rows),
                errorMessage=rows[0].get("error_msg"),
            )
        )
    return out


def _status_out(
    engine: "ITextIndexingEngine",
    jobs_queue: "IJobQueue",
    metadata_db: "MetadataDB",
    image_queue: "IImageJobQueue",
) -> IndexStatusOut:
    status = engine.status()
    failed = [
        FailedFileOut(
            path=row.get("file_path", ""),
            errorCode=row.get("error_code"),
            errorMessage=row.get("error_msg"),
        )
        for row in jobs_queue.list_by_status("failed")
    ]
    counts = {str(k): v for k, v in status["counts"].items()}
    current_file, current_stage = _current_work(jobs_queue, counts)
    return IndexStatusOut(
        counts=counts,
        enqueued=status["enqueued"],
        vlmCallsUsed=status.get("vlmCallsUsed", 0),
        vlmCallsLimit=status.get("vlmCallsLimit", 0),
        discoveryDone=status["discovery_done"],
        active=status["active"],
        failedFiles=failed,
        indexedFiles=metadata_db.count_files(),
        currentFile=current_file,
        currentStage=current_stage,
        partialFiles=_partial_files(jobs_queue, image_queue),
        paused=bool(status.get("paused", False)),
    )
