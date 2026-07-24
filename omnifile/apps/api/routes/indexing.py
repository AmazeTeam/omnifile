"""Library's backend surface: start/poll/remove.

No first-class "source" concept here -- per the approved Library UX & IA
discovery, that's a frontend-only v1 concept (a local, swappable list of
folders). The backend only knows about one global indexing run and a flat,
permanent file index; this module doesn't invent anything beyond that.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from omnifile.apps.api.dependencies import (
    get_chunk_store,
    get_indexing_engine,
    get_jobs_queue,
    get_metadata_db,
    get_vector_store,
)

if TYPE_CHECKING:
    from omnifile.modules.buffer.contracts.buffer import IJobQueue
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


class IndexStatusOut(BaseModel):
    counts: dict[str, int]
    enqueued: int
    discoveryDone: bool
    active: bool
    # Real per-file detail, not just the aggregate count already in `counts`
    # -- Library's file-level failure view reads this directly.
    failedFiles: list[FailedFileOut]


class RemoveResult(BaseModel):
    deletedCount: int


@router.post("/index", status_code=202)
def start_index(
    payload: IndexRequest,
    engine: "ITextIndexingEngine" = Depends(get_indexing_engine),
    jobs_queue: "IJobQueue" = Depends(get_jobs_queue),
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
    return _status_out(engine, jobs_queue)


@router.get("/index/status")
def index_status(
    engine: "ITextIndexingEngine" = Depends(get_indexing_engine),
    jobs_queue: "IJobQueue" = Depends(get_jobs_queue),
) -> IndexStatusOut:
    return _status_out(engine, jobs_queue)


@router.delete("/index")
def remove_folder(
    path: str,
    metadata_db: "MetadataDB" = Depends(get_metadata_db),
    chunk_store: "ChunkStore" = Depends(get_chunk_store),
    jobs_queue: "IJobQueue" = Depends(get_jobs_queue),
    vector_store: "IVectorStore" = Depends(get_vector_store),
) -> RemoveResult:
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
        "Removed %d indexed file(s) and %d job record(s) under %s, including vectors.",
        len(done_job_ids),
        len(all_job_ids),
        path,
    )
    return RemoveResult(deletedCount=len(done_job_ids))


def _np_int64(ids: list[int]):
    import numpy as np

    return np.asarray(ids, dtype=np.int64)


def _status_out(engine: "ITextIndexingEngine", jobs_queue: "IJobQueue") -> IndexStatusOut:
    status = engine.status()
    failed = [
        FailedFileOut(
            path=row.get("file_path", ""),
            errorCode=row.get("error_code"),
            errorMessage=row.get("error_msg"),
        )
        for row in jobs_queue.list_by_status("failed")
    ]
    return IndexStatusOut(
        counts={str(k): v for k, v in status["counts"].items()},
        enqueued=status["enqueued"],
        discoveryDone=status["discovery_done"],
        active=status["active"],
        failedFiles=failed,
    )
