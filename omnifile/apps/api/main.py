"""FastAPI entry point -- run with `uvicorn omnifile.apps.api.main:app --reload`.

Wires the real retrieval and metadata-storage layers once at startup (not
per-request -- build_search_service loads an embedding model and opens store
connections) and exposes them to routes via app.state + dependencies.py.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from omnifile.apps.api.routes.search import router as search_router
from omnifile.config.env import load_local_env
from omnifile.config.worker import WorkerConfig

logger = logging.getLogger(__name__)

# The Vite dev server and the Tauri webview are the only real callers today;
# no public deployment exists yet, so this stays a short explicit allowlist
# rather than a wildcard.
_DEV_ORIGINS = ["http://localhost:1420", "http://127.0.0.1:1420", "tauri://localhost"]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    load_local_env()

    from omnifile.modules.metadata_storage.infrastructure.postgres import PostgresMetadataDB
    from omnifile.modules.retrieval.application.factory import build_search_service

    worker_config = WorkerConfig()
    app.state.search_service = build_search_service(worker_config)
    app.state.metadata_db = PostgresMetadataDB(worker_config.metadata_database_url)
    logger.info("apps/api ready: search service and metadata store wired.")

    yield


app = FastAPI(title="OmniFile API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_DEV_ORIGINS,
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, bool]:
    return {"reachable": True}


app.include_router(search_router)
