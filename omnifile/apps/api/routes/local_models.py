"""Local (sentence-transformers/HuggingFace) embedding model management:
list what's cached, and pull a missing one with progress. The "local"
embedding provider's counterpart to routes/ollama.py -- same
IModelRegistry port, same in-process pull-progress pattern
(app.state.model_pull_status, shared with Ollama's pulls: HF repo ids
always contain a "/" and Ollama tags never do, so the two never collide),
just a different adapter underneath. Desktop-only -- cloud has no local
embedding provider.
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
from omnifile.modules.model_management.infrastructure.huggingface_model_client import (
    HuggingFaceModelClient,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/local-models", tags=["local-models"])


class LocalModelOut(BaseModel):
    name: str
    sizeBytes: int
    modifiedAt: str | None = None


class LocalModelsOut(BaseModel):
    models: list[LocalModelOut] = []


class LocalModelPullRequest(BaseModel):
    model: str


class LocalModelPullStatusOut(BaseModel):
    model: str
    status: str
    completedBytes: int
    totalBytes: int
    fraction: float
    done: bool
    error: str | None = None


@router.get("/models")
def list_models() -> LocalModelsOut:
    installed = HuggingFaceModelClient().list_installed()
    return LocalModelsOut(
        models=[
            LocalModelOut(name=m.name, sizeBytes=m.size_bytes, modifiedAt=m.modified_at)
            for m in installed
        ]
    )


@router.post("/models/pull", status_code=202)
def pull_model(payload: LocalModelPullRequest, request: Request) -> LocalModelPullStatusOut:
    model = payload.model
    status_map: dict[str, PullProgress] = request.app.state.model_pull_status

    if status_map.get(model) is not None and not status_map[model].done:
        raise HTTPException(409, f"'{model}' is already downloading.")

    initial = PullProgress(status="starting")
    status_map[model] = initial

    def _run() -> None:
        client = HuggingFaceModelClient()
        try:
            client.pull(model, on_progress=lambda p: status_map.__setitem__(model, p))
        except ModelRegistryError as exc:
            logger.warning("Pull failed for '%s': %s", model, exc)
            status_map[model] = PullProgress(status="error", done=True, error=str(exc))

    threading.Thread(target=_run, daemon=True, name=f"hf-pull-{model}").start()

    return LocalModelPullStatusOut(
        model=model,
        status=initial.status,
        completedBytes=initial.completed_bytes,
        totalBytes=initial.total_bytes,
        fraction=initial.fraction,
        done=initial.done,
        error=initial.error,
    )


@router.get("/models/pull/status")
def pull_status(model: str, request: Request) -> LocalModelPullStatusOut:
    status_map: dict[str, PullProgress] = request.app.state.model_pull_status
    progress = status_map.get(model)
    if progress is None:
        raise HTTPException(404, f"No pull in progress or recorded for '{model}'.")
    return LocalModelPullStatusOut(
        model=model,
        status=progress.status,
        completedBytes=progress.completed_bytes,
        totalBytes=progress.total_bytes,
        fraction=progress.fraction,
        done=progress.done,
        error=progress.error,
    )
