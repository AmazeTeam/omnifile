"""BEIR benchmark backend -- TEST MODE ONLY.

Registered by main.py *only* when ``OMNIFILE_ENABLE_BENCHMARK=1``, so a normal
apps/api process never exposes these endpoints. This is a thin HTTP wrapper over
``omnifile.modules.benchmark.service`` (index / score / batch) -- no benchmark
logic lives here.

Long operations (a full-corpus index runs for minutes) execute on a background
thread; the frontend polls ``GET /benchmark/status/{job_id}``. Only one job runs
at a time (409 while busy), mirroring the app's own indexing pattern.

Isolation: every dataset is indexed into its OWN database
(``omnifile_beir_<name>``) plus ``data/beir/<name>/`` -- the product database is
never touched. The datasets endpoint surfaces those locations so the UI can show
that benchmarking is fully isolated.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Literal, Optional
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi import Query as QueryParam
from fastapi.responses import Response
from pydantic import BaseModel

from omnifile.modules.benchmark import service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/benchmark")


# ── background job model ─────────────────────────────────────────────────────
@dataclass
class _BenchJob:
    job_id: str
    operation: str  # "index" | "score" | "batch"
    params: dict
    provenance: dict
    status: str = "running"  # running | done | error
    phase: str = "starting"
    current: int = 0
    total: int = 0
    docs_per_sec: float = 0.0
    started_at: float = field(default_factory=time.time)
    # When the CURRENT countable phase began. ETA must be derived from this, not
    # from started_at: both index and score spend most of their time in setup
    # (download / BM25 build) before the first countable unit, so dividing by
    # whole-job elapsed badly over-estimates the remaining time -- and in a batch
    # the counter also resets per dataset.
    phase_started_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None
    error: Optional[str] = None
    result: Optional[dict] = None  # {"manifest": ...} (index) or {"results": {...}} (score/batch)
    log: list[str] = field(default_factory=list)
    # batch-only dataset tracking
    datasets_total: int = 0
    datasets_done: int = 0
    current_dataset: Optional[str] = None
    # Co-operative cancellation: a long runner checks this between units of
    # work and stops cleanly, keeping whatever it already committed. There is
    # no way to kill a thread mid-call, so only runners that opt in (Auto
    # Judge) are cancellable.
    cancel_event: threading.Event = field(default_factory=threading.Event)

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def note(self, message: str) -> None:
        # Bounded so a long batch can't grow the log without limit.
        self.log.append(message)
        if len(self.log) > 500:
            del self.log[: len(self.log) - 500]

    def set_phase(self, phase: str) -> None:
        """Enter a new phase: resets the counter (each phase counts its own
        units) and restarts the ETA clock."""
        if phase == self.phase:
            return
        self.phase = phase
        self.current = 0
        self.total = 0
        self.docs_per_sec = 0.0
        self.phase_started_at = time.time()
        self.note(f"— {phase}")


class _JobManager:
    """Holds the single in-flight job and the last completed one.

    Only one benchmark runs at a time; a full multi-job registry would be more
    than needed. The last finished job is retained so its result/export stays
    fetchable after completion.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._current: Optional[_BenchJob] = None
        self._last: Optional[_BenchJob] = None

    def get(self, job_id: str) -> Optional[_BenchJob]:
        with self._lock:
            for job in (self._current, self._last):
                if job is not None and job.job_id == job_id:
                    return job
        return None

    def running(self) -> Optional[_BenchJob]:
        with self._lock:
            if self._current is not None and self._current.status == "running":
                return self._current
        return None

    def cancel(self, job_id: str) -> bool:
        """Ask a running job to stop. Returns False if it isn't running."""
        job = self.get(job_id)
        if job is None or job.status != "running":
            return False
        job.cancel_event.set()
        job.note("cancellation requested")
        return True

    def start(self, job: _BenchJob, runner: Callable[[_BenchJob], None]) -> bool:
        with self._lock:
            if self._current is not None and self._current.status == "running":
                return False
            self._current = job
        threading.Thread(target=self._run, args=(job, runner), name=f"bench-{job.operation}",
                         daemon=True).start()
        return True

    def _run(self, job: _BenchJob, runner: Callable[[_BenchJob], None]) -> None:
        try:
            runner(job)
            job.status = "done"
            job.phase = "done"
        except Exception as exc:  # noqa: BLE001 - surface any failure to the UI
            logger.exception("Benchmark job %s (%s) failed", job.job_id, job.operation)
            job.status = "error"
            job.error = f"{type(exc).__name__}: {exc}"
            job.note(f"ERROR: {job.error}")
        finally:
            job.finished_at = time.time()
            with self._lock:
                self._last = job
                self._current = None


_manager = _JobManager()


# ── wire models ──────────────────────────────────────────────────────────────
class RunRequest(BaseModel):
    operation: Literal["index", "score", "batch"]
    dataset: Optional[str] = None            # index / score
    datasets: Optional[list[str]] = None      # batch (None = all known)
    docs: int = 0
    queries: int = 50
    topK: int = 10
    force: bool = False
    useReranker: bool = False
    rerankerModel: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    extractWorkers: int = 2
    embedWorkers: int = 8
    storeWorkers: int = 1


# ── helpers ──────────────────────────────────────────────────────────────────
def _embedder(request: Request):
    return request.app.state.embedder


def _base_url(request: Request) -> str:
    return request.app.state.worker_config.metadata_database_url


def _product_db_name(request: Request) -> str:
    from urllib.parse import urlsplit

    return urlsplit(_base_url(request)).path.lstrip("/") or "?"


def _git_commit() -> Optional[str]:
    import subprocess

    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=2,
        )
        return out.stdout.strip() or None
    except Exception:  # noqa: BLE001 - provenance is best-effort
        return None


def _provenance(request: Request, payload: RunRequest) -> dict:
    """Reproducibility metadata captured at run time: chunking, BM25/hybrid
    retrieval config, embedding model, reranker, top_k, git commit, timestamp."""
    from datetime import datetime, timezone

    from omnifile.config.retrieval import RetrievalConfig
    from omnifile.modules.chunker.infrastructure.chunker import RecursiveChunker

    chunker = RecursiveChunker()
    rc = RetrievalConfig()
    return {
        "embeddingModel": request.app.state.worker_config.embedding_model_name,
        "topK": payload.topK,
        "useReranker": payload.useReranker,
        "rerankerModel": payload.rerankerModel if payload.useReranker else None,
        "chunkConfig": {"chunkSize": chunker.chunk_size, "chunkOverlap": chunker.chunk_overlap},
        "retrievalConfig": {
            "denseWeight": rc.dense_weight,
            "sparseWeight": rc.sparse_weight,
            "rrfK": rc.rrf_k,
            "candidateMultiplier": rc.candidate_multiplier,
        },
        "gitCommit": _git_commit(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def _status_dict(job: _BenchJob) -> dict:
    now = job.finished_at or time.time()
    elapsed = max(0.0, now - job.started_at)
    # ETA from the rate observed WITHIN the current phase (see phase_started_at):
    # counting starts only after setup, so whole-job elapsed would inflate it.
    eta = None
    if job.status == "running" and job.total > 0 and job.current > 0:
        phase_elapsed = max(0.0, now - job.phase_started_at)
        rate = job.current / phase_elapsed if phase_elapsed > 0 else 0.0
        if rate > 0:
            eta = max(0.0, (job.total - job.current) / rate)
    return {
        "jobId": job.job_id,
        "operation": job.operation,
        "status": job.status,
        "phase": job.phase,
        "current": job.current,
        "total": job.total,
        # True while the job is working on something with no countable units
        # (download, BM25 build) -- the UI shows an indeterminate bar instead of
        # a stuck 0%.
        "indeterminate": job.status == "running" and job.total == 0,
        "docsPerSec": round(job.docs_per_sec, 2),
        "elapsedSeconds": round(elapsed, 1),
        "phaseElapsedSeconds": round(max(0.0, now - job.phase_started_at), 1),
        "etaSeconds": round(eta, 1) if eta is not None else None,
        "datasetsTotal": job.datasets_total,
        "datasetsDone": job.datasets_done,
        "currentDataset": job.current_dataset,
        "cancelled": job.cancelled,
        "error": job.error,
        "log": list(job.log[-100:]),
    }


# ── runners (executed on the background thread) ──────────────────────────────
def _make_runner(request: Request, payload: RunRequest) -> Callable[[_BenchJob], None]:
    embedder = _embedder(request)
    base_url = _base_url(request)
    op = payload.operation

    def run_index(job: _BenchJob) -> None:
        dataset = payload.dataset
        job.current_dataset = dataset

        def on_index(done: int, total: int, dps: float) -> None:
            job.current, job.total, job.docs_per_sec = done, total, dps

        manifest = service.index_dataset(
            dataset, base_url=base_url, embedder=embedder,
            docs=payload.docs, force=payload.force or not service.is_indexed(dataset),
            extract_workers=payload.extractWorkers, embed_workers=payload.embedWorkers,
            store_workers=payload.storeWorkers,
            progress_cb=on_index, phase_cb=job.set_phase,
        )
        job.result = {"manifest": manifest}
        job.note(f"[{dataset}] indexed {manifest['n_docs']} docs in "
                 f"{manifest['elapsed_seconds']:.1f}s ({manifest['docs_per_sec']:.2f}/s)")

    def run_score(job: _BenchJob) -> None:
        dataset = payload.dataset
        job.current_dataset = dataset

        def on_score(done: int, total: int) -> None:
            job.current, job.total = done, total

        result = service.score_dataset(
            dataset, base_url=base_url, embedder=embedder,
            queries=payload.queries, top_k=payload.topK,
            use_reranker=payload.useReranker, reranker_model=payload.rerankerModel,
            progress_cb=on_score, phase_cb=job.set_phase,
        )
        job.result = {"results": {dataset: result}}
        job.note(f"[{dataset}] scored {result['queries']} queries — hybrid "
                 f"nDCG@{result['top_k']}={result['reports']['hybrid']['ndcg']:.4f}")

    def run_batch(job: _BenchJob) -> None:
        names = payload.datasets if payload.datasets else list(service.DATASETS.keys())
        job.datasets_total = len(names)

        def on_start(name: str) -> None:
            job.current_dataset = name
            job.note(f"[{name}] starting ({job.datasets_done + 1}/{job.datasets_total})")

        def on_index(done: int, total: int, dps: float) -> None:
            job.current, job.total, job.docs_per_sec = done, total, dps

        def on_score(done: int, total: int) -> None:
            job.current, job.total = done, total

        def on_done(name: str, res: Optional[dict], err: Optional[str]) -> None:
            job.datasets_done += 1
            if err is not None:
                job.note(f"[{name}] FAILED: {err}")
            else:
                job.note(f"[{name}] done — hybrid nDCG@{res['top_k']}="
                         f"{res['reports']['hybrid']['ndcg']:.4f}")

        results = service.batch_run(
            base_url=base_url, embedder=embedder, datasets=names,
            docs=payload.docs, queries=payload.queries, top_k=payload.topK,
            force=payload.force, use_reranker=payload.useReranker,
            reranker_model=payload.rerankerModel,
            extract_workers=payload.extractWorkers, embed_workers=payload.embedWorkers,
            store_workers=payload.storeWorkers,
            index_progress_cb=on_index, score_progress_cb=on_score, phase_cb=job.set_phase,
            on_dataset_start=on_start, on_dataset_done=on_done,
        )
        job.result = {"results": results}
        job.current_dataset = None

    return {"index": run_index, "score": run_score, "batch": run_batch}[op]


# ── endpoints ────────────────────────────────────────────────────────────────
@router.get("/datasets")
def datasets(request: Request) -> dict:
    rows = service.list_datasets()
    for row in rows:
        row["dbName"] = service.dataset_db_name(row["name"])
        row["dataDir"] = str(service.dataset_dir(row["name"]))
    return {
        "datasets": rows,
        "productDatabase": _product_db_name(request),
        "known": list(service.DATASETS.keys()),
    }


@router.post("/run", status_code=202)
def run(payload: RunRequest, request: Request) -> dict:
    if payload.operation in ("index", "score") and not payload.dataset:
        raise HTTPException(status_code=422, detail=f"'{payload.operation}' requires a dataset.")

    busy = _manager.running()
    if busy is not None:
        raise HTTPException(
            status_code=409,
            detail=f"A benchmark job is already running ({busy.operation}, id {busy.job_id}).",
        )

    job = _BenchJob(
        job_id=uuid4().hex,
        operation=payload.operation,
        params=payload.model_dump(),
        provenance=_provenance(request, payload),
    )
    started = _manager.start(job, _make_runner(request, payload))
    if not started:  # lost a race for the single slot
        raise HTTPException(status_code=409, detail="A benchmark job is already running.")

    logger.info("Benchmark %s started (job %s)", payload.operation, job.job_id)
    return {"jobId": job.job_id, "status": job.status, "operation": job.operation}


@router.post("/cancel/{job_id}")
def cancel(job_id: str) -> dict:
    """Request cancellation. Work already committed is kept."""
    return {"cancelled": _manager.cancel(job_id)}


@router.get("/status/{job_id}")
def status(job_id: str) -> dict:
    job = _manager.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Unknown job id.")
    return _status_dict(job)


@router.get("/result/{job_id}")
def result(job_id: str) -> dict:
    job = _manager.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Unknown job id.")
    if job.status == "running":
        raise HTTPException(status_code=409, detail="Job is still running.")
    if job.status == "error":
        raise HTTPException(status_code=400, detail=job.error or "Job failed.")
    return {
        "jobId": job.job_id,
        "operation": job.operation,
        "provenance": job.provenance,
        "result": job.result,
    }


@router.get("/export")
def export(
    jobId: str = QueryParam(...),
    format: Literal["json", "csv"] = QueryParam("json"),
) -> Response:
    job = _manager.get(jobId)
    if job is None or job.status != "done" or not job.result:
        raise HTTPException(status_code=404, detail="No completed result for that job id.")

    results = job.result.get("results")
    if results is None:
        # An index job has a manifest, not a scored results dict -> JSON only.
        import json

        body = json.dumps({"provenance": job.provenance, **job.result}, indent=2)
        return Response(content=body, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="benchmark_{jobId}.json"'})

    if format == "csv":
        body = service.results_to_csv(results)
        media, ext = "text/csv", "csv"
    else:
        body = service.results_to_json(results)
        media, ext = "application/json", "json"
    return Response(content=body, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="benchmark_{jobId}.{ext}"'})
