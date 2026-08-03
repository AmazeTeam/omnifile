"""Corpus evaluation endpoints -- TEST MODE ONLY (same gate as routes/benchmark.py).

Thin HTTP wrapper over ``modules.benchmark.application.corpus_eval``; no
evaluation logic lives here. The two long operations (building the corpus
index, generating queries) run on the shared background-job runner from
routes/benchmark.py, so the whole page uses one polling contract and only one
heavy job can run at a time.
"""
from __future__ import annotations

import logging
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi import Query as QueryParam
from fastapi.responses import Response
from pydantic import BaseModel

from omnifile.apps.api.routes.benchmark import _BenchJob, _manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/eval")


def _service(request: Request):
    return request.app.state.corpus_eval_service


# ── wire models ──────────────────────────────────────────────────────────────
class CreateProjectRequest(BaseModel):
    name: str
    paths: list[str]


class GenerateRequest(BaseModel):
    count: int = 20


class RunRequest(BaseModel):
    topK: int = 10


class JudgeRequest(BaseModel):
    queryId: str
    # String, not int: a chunk's vector_id exceeds JavaScript's safe-integer
    # range, so a number would arrive silently rounded and label the wrong
    # (non-existent) chunk. See CorpusEvalService.judging_queue.
    vectorId: str
    label: Literal["relevant", "not_relevant", "highly_relevant"]


class QueryTextRequest(BaseModel):
    text: str


class AutoJudgeRequest(BaseModel):
    """``overwriteExisting`` re-runs over previous LLM/pre-seeded suggestions;
    human judgments are never overwritten either way."""

    overwriteExisting: bool = False


# ── projects ─────────────────────────────────────────────────────────────────
@router.get("/projects")
def list_projects(request: Request) -> dict:
    return {"projects": _service(request).list_projects()}


@router.post("/projects", status_code=201)
def create_project(payload: CreateProjectRequest, request: Request) -> dict:
    if not payload.paths:
        raise HTTPException(status_code=422, detail="Select at least one file or folder.")
    return _service(request).create_project(payload.name, payload.paths)


@router.get("/projects/{project_id}")
def get_project(project_id: str, request: Request) -> dict:
    project = _service(request).get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Unknown project.")
    return project


@router.delete("/projects/{project_id}")
def delete_project(project_id: str, request: Request) -> dict:
    _service(request).delete_project(project_id)
    return {"ok": True}


# ── long-running steps (background job + polling, same as /benchmark) ────────
def _start(request: Request, operation: str, runner) -> dict:
    from uuid import uuid4

    busy = _manager.running()
    if busy is not None:
        raise HTTPException(
            status_code=409,
            detail=f"A job is already running ({busy.operation}).",
        )
    job = _BenchJob(job_id=uuid4().hex, operation=operation, params={}, provenance={})
    if not _manager.start(job, runner):
        raise HTTPException(status_code=409, detail="A job is already running.")
    return {"jobId": job.job_id, "status": job.status, "operation": operation}


@router.post("/projects/{project_id}/build", status_code=202)
def build_corpus(project_id: str, request: Request) -> dict:
    service = _service(request)

    def runner(job: _BenchJob) -> None:
        def on_progress(done: int, total: int, dps: float) -> None:
            job.current, job.total, job.docs_per_sec = done, total, dps

        job.current_dataset = project_id
        service.build_corpus(project_id, progress_cb=on_progress, phase_cb=job.set_phase)
        job.note(f"[{project_id}] corpus indexed")

    return _start(request, "build", runner)


@router.post("/projects/{project_id}/generate", status_code=202)
def generate_queries(project_id: str, payload: GenerateRequest, request: Request) -> dict:
    service = _service(request)

    def runner(job: _BenchJob) -> None:
        def on_progress(done: int, total: int) -> None:
            job.current, job.total = done, total

        job.current_dataset = project_id
        generated = service.generate_queries(
            project_id, payload.count, progress_cb=on_progress, phase_cb=job.set_phase
        )
        job.note(f"[{project_id}] generated {len(generated)} queries")

    return _start(request, "generate", runner)


@router.post("/projects/{project_id}/run", status_code=202)
def run_retrieval(project_id: str, payload: RunRequest, request: Request) -> dict:
    service = _service(request)

    def runner(job: _BenchJob) -> None:
        def on_progress(done: int, total: int) -> None:
            job.current, job.total = done, total

        job.current_dataset = project_id
        service.run_retrieval(
            project_id, top_k=payload.topK, progress_cb=on_progress, phase_cb=job.set_phase
        )
        job.note(f"[{project_id}] retrieval complete for all strategies")

    return _start(request, "retrieve", runner)


# ── queries ──────────────────────────────────────────────────────────────────
@router.get("/projects/{project_id}/queries")
def list_queries(project_id: str, request: Request) -> dict:
    return {"queries": [q.to_dict() for q in _service(request).list_queries(project_id)]}


@router.post("/projects/{project_id}/queries")
def add_query(project_id: str, payload: QueryTextRequest, request: Request) -> dict:
    if not payload.text.strip():
        raise HTTPException(status_code=422, detail="Query text is required.")
    return _service(request).add_query(project_id, payload.text).to_dict()


@router.put("/projects/{project_id}/queries/{query_id}")
def update_query(
    project_id: str, query_id: str, payload: QueryTextRequest, request: Request
) -> dict:
    updated = _service(request).update_query(project_id, query_id, payload.text)
    if updated is None:
        raise HTTPException(status_code=404, detail="Unknown query.")
    return updated.to_dict()


@router.delete("/projects/{project_id}/queries/{query_id}")
def delete_query(project_id: str, query_id: str, request: Request) -> dict:
    _service(request).delete_query(project_id, query_id)
    return {"ok": True}


# ── judging + metrics ────────────────────────────────────────────────────────
@router.get("/projects/{project_id}/judging")
def judging_queue(
    project_id: str,
    request: Request,
    strategy: Optional[str] = QueryParam(None),
) -> dict:
    return {"queries": _service(request).judging_queue(project_id, strategy)}


@router.post("/projects/{project_id}/auto-judge", status_code=202)
def auto_judge(project_id: str, payload: AutoJudgeRequest, request: Request) -> dict:
    """Label unjudged results with an LLM. Suggestions only -- a human label is
    never overwritten, and every prediction stays editable."""
    service = _service(request)

    def runner(job: _BenchJob) -> None:
        def on_progress(done: int, total: int) -> None:
            job.current, job.total = done, total

        job.current_dataset = project_id
        summary = service.auto_judge(
            project_id,
            overwrite_existing=payload.overwriteExisting,
            progress_cb=on_progress,
            phase_cb=job.set_phase,
            should_cancel=lambda: job.cancelled,
        )
        job.note(
            f"[{project_id}] auto-judged {summary['labelled']}/{summary['total']}"
            + (f", {summary['failed']} unusable" if summary["failed"] else "")
            + (" (cancelled)" if summary["cancelled"] else "")
        )

    return _start(request, "auto-judge", runner)


@router.post("/projects/{project_id}/judge")
def judge(project_id: str, payload: JudgeRequest, request: Request) -> dict:
    try:
        vector_id = int(payload.vectorId)
    except ValueError:
        raise HTTPException(status_code=422, detail="vectorId must be an integer string.")
    _service(request).judge(project_id, payload.queryId, vector_id, payload.label)
    return {"ok": True}


@router.get("/projects/{project_id}/metrics")
def metrics(project_id: str, request: Request) -> dict:
    return _service(request).metrics(project_id)


@router.get("/projects/{project_id}/export")
def export(
    project_id: str,
    request: Request,
    format: Literal["json", "csv"] = QueryParam("json"),
) -> Response:
    import pathlib

    path = _service(request).export(project_id, format)
    body = pathlib.Path(path).read_text(encoding="utf-8")
    media = "text/csv" if format == "csv" else "application/json"
    return Response(
        content=body,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{project_id}.{format}"'},
    )
