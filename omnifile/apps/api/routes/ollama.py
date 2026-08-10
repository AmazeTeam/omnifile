"""Ollama model management: list installed models, pull a missing one with
progress, and recommend models for the local machine. Desktop-only (cloud
has no local machine to run Ollama on) -- these types stay in this file
rather than apps_shared/wire.py, same precedent as IndexStatusOut in
routes/indexing.py.

Pull progress is tracked in-process (app.state.model_pull_status), polled by
the frontend every couple of seconds -- the same pattern /index/status
already uses for a multi-minute background operation, not a new streaming
mechanism. Like that other in-process status, a backend restart loses
in-flight progress; the frontend's next poll after a restart gets a 404 and
re-shows the "not installed, download it" affordance, which is the correct
recovery (the pull itself did not resume, so nothing else would be honest).
"""
from __future__ import annotations

import logging
import threading

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from omnifile.modules.model_management.contracts.model_registry import (
    ModelRegistryError,
    PullProgress,
)
from omnifile.modules.model_management.domain.recommendations import Role
from omnifile.modules.model_management.infrastructure.machine_spec import detect as detect_machine
from omnifile.modules.model_management.infrastructure.ollama_model_client import (
    OllamaModelClient,
    names_match,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ollama", tags=["ollama"])


class OllamaModelOut(BaseModel):
    name: str
    sizeBytes: int
    digest: str
    modifiedAt: str | None = None


class OllamaModelsOut(BaseModel):
    reachable: bool
    models: list[OllamaModelOut] = []
    error: str | None = None


class OllamaPullRequest(BaseModel):
    model: str


class OllamaPullStatusOut(BaseModel):
    model: str
    status: str
    completedBytes: int
    totalBytes: int
    fraction: float
    done: bool
    error: str | None = None


class MachineSpecOut(BaseModel):
    totalRamGb: float
    cpuArch: str
    osName: str
    cpuCores: int


class ModelRecommendationOut(BaseModel):
    role: str
    model: str
    minRamGb: float
    approxSizeGb: float
    notes: str
    installed: bool


class RecommendationsOut(BaseModel):
    machine: MachineSpecOut
    recommendations: list[ModelRecommendationOut]
    reachable: bool


def _client(request: Request) -> OllamaModelClient:
    """One client per request, pointed at whichever Ollama server is
    currently configured -- reads embedding_config's ollama_base_url as the
    single shared source (see SETTINGS_TABLE's own comment: LLM/VLM/embedding
    all point at the same local server in practice)."""
    base_url = request.app.state.embedding_config.ollama_base_url
    return OllamaModelClient(base_url)


@router.get("/models")
def list_models(request: Request) -> OllamaModelsOut:
    try:
        installed = _client(request).list_installed()
    except ModelRegistryError as exc:
        return OllamaModelsOut(reachable=False, error=str(exc))
    return OllamaModelsOut(
        reachable=True,
        models=[
            OllamaModelOut(
                name=m.name, sizeBytes=m.size_bytes, digest=m.digest, modifiedAt=m.modified_at
            )
            for m in installed
        ],
    )


@router.post("/models/pull", status_code=202)
def pull_model(payload: OllamaPullRequest, request: Request) -> OllamaPullStatusOut:
    model = payload.model
    base_url = request.app.state.embedding_config.ollama_base_url
    status_map: dict[str, PullProgress] = request.app.state.model_pull_status

    if status_map.get(model) is not None and not status_map[model].done:
        raise HTTPException(409, f"'{model}' is already downloading.")

    initial = PullProgress(status="starting")
    status_map[model] = initial

    def _run() -> None:
        client = OllamaModelClient(base_url)
        try:
            client.pull(model, on_progress=lambda p: status_map.__setitem__(model, p))
        except ModelRegistryError as exc:
            logger.warning("Pull failed for '%s': %s", model, exc)
            status_map[model] = PullProgress(status="error", done=True, error=str(exc))

    threading.Thread(target=_run, daemon=True, name=f"ollama-pull-{model}").start()

    return OllamaPullStatusOut(
        model=model,
        status=initial.status,
        completedBytes=initial.completed_bytes,
        totalBytes=initial.total_bytes,
        fraction=initial.fraction,
        done=initial.done,
        error=initial.error,
    )


@router.get("/models/pull/status")
def pull_status(model: str, request: Request) -> OllamaPullStatusOut:
    status_map: dict[str, PullProgress] = request.app.state.model_pull_status
    progress = status_map.get(model)
    if progress is None:
        raise HTTPException(404, f"No pull in progress or recorded for '{model}'.")
    return OllamaPullStatusOut(
        model=model,
        status=progress.status,
        completedBytes=progress.completed_bytes,
        totalBytes=progress.total_bytes,
        fraction=progress.fraction,
        done=progress.done,
        error=progress.error,
    )


@router.get("/recommendations")
def recommendations(request: Request, role: Role | None = None) -> RecommendationsOut:
    from omnifile.modules.model_management.domain.recommendations import recommend

    spec = detect_machine()
    machine_out = MachineSpecOut(
        totalRamGb=spec.total_ram_gb,
        cpuArch=spec.cpu_arch,
        osName=spec.os_name,
        cpuCores=spec.cpu_cores,
    )

    try:
        installed_names = [m.name for m in _client(request).list_installed()]
        reachable = True
    except ModelRegistryError:
        installed_names = []
        reachable = False

    recs = [
        ModelRecommendationOut(
            role=r.role,
            model=r.model,
            minRamGb=r.min_ram_gb,
            approxSizeGb=r.approx_size_gb,
            notes=r.notes,
            installed=any(names_match(name, r.model) for name in installed_names),
        )
        for r in recommend(spec, role)
    ]
    return RecommendationsOut(machine=machine_out, recommendations=recs, reachable=reachable)
