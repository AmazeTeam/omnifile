"""POST /index, GET /index/status -- index the user's connected Drive folder.

No local-folder path accepted anywhere here (unlike apps/api's desktop
/index, which takes a filesystem path) -- production indexing is Drive-only
per Milestone 3's scope; local folders stay test-only
(tests/unit/test_cloud_tenant_isolation.py exercises the engine directly).

Rebuilds only when this endpoint is actually called -- selecting a folder
(routes/drive.py) never touches indexed data by itself.
"""
from __future__ import annotations

import logging
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from omnifile.apps.api_cloud import drive_client
from omnifile.apps.api_cloud.dependencies import (
    get_config,
    get_current_user,
    get_drive_store,
    get_tenant_services,
)
from omnifile.apps.api_cloud.drive_ingest import ingest_drive_folder
from omnifile.apps.api_cloud.tenant_db import clear_tenant_index

if TYPE_CHECKING:
    from omnifile.apps.api_cloud.drive_store import DriveStore
    from omnifile.apps.api_cloud.store import CloudUser
    from omnifile.apps.api_cloud.tenant_services import TenantServices
    from omnifile.config.cloud import CloudConfig

logger = logging.getLogger(__name__)

router = APIRouter()


class IndexStatusOut(BaseModel):
    counts: dict[str, int]
    enqueued: int
    discoveryDone: bool
    active: bool
    filesDownloaded: int | None = None


@router.post("/index", status_code=202)
def start_index(
    user: "CloudUser" = Depends(get_current_user),
    config: "CloudConfig" = Depends(get_config),
    drive_store: "DriveStore" = Depends(get_drive_store),
    services: "TenantServices" = Depends(get_tenant_services),
) -> IndexStatusOut:
    connection = drive_store.get_connection(user.id)
    if connection is None or connection.folder_id is None:
        raise HTTPException(status_code=400, detail="No Drive folder selected yet.")

    if services.indexing_engine.status()["active"]:
        raise HTTPException(status_code=409, detail="An indexing run is already active.")

    refresh_token = drive_store.get_refresh_token(user.id)
    if refresh_token is None:
        raise HTTPException(status_code=400, detail="Google Drive isn't connected.")
    try:
        access_token = drive_client.refresh_access_token(
            refresh_token, config.google_client_id, config.google_client_secret
        )
    except drive_client.DriveError as exc:
        logger.exception("Drive token refresh failed for user %s.", user.id)
        raise HTTPException(status_code=502, detail="Couldn't reach Google Drive.") from exc

    # Rebuild, not append: this is the one place the tenant's index is ever
    # cleared, and only because indexing was actually requested.
    clear_tenant_index(services.worker_config.metadata_database_url)

    temp_dir = Path(tempfile.mkdtemp(prefix="omnifile_drive_"))
    try:
        downloaded = ingest_drive_folder(access_token, connection.folder_id, temp_dir)
    except drive_client.DriveError as exc:
        logger.exception("Downloading Drive folder failed for user %s.", user.id)
        raise HTTPException(status_code=502, detail="Couldn't download Drive folder.") from exc

    # Reused across runs (see the engine's own docstring); stop() first is a
    # safe no-op if nothing is running, and avoids "already started" on a
    # second index request in this same process -- same reasoning as
    # apps/api/routes/indexing.py's desktop /index route.
    services.indexing_engine.stop()

    # The previous run's download directory is safe to remove now: stop()
    # already joined every worker thread, so nothing can still be reading
    # from it. Without this, every /index call leaked a fresh
    # tempfile.mkdtemp() directory for the life of the process.
    if services.last_drive_temp_dir is not None:
        shutil.rmtree(services.last_drive_temp_dir, ignore_errors=True)

    services.indexing_engine.start(temp_dir, recursive=False)
    services.last_drive_temp_dir = temp_dir

    status = services.indexing_engine.status()
    return IndexStatusOut(
        counts={str(k): v for k, v in status["counts"].items()},
        enqueued=status["enqueued"],
        discoveryDone=status["discovery_done"],
        active=status["active"],
        filesDownloaded=downloaded,
    )


@router.get("/index/status")
def index_status(services: "TenantServices" = Depends(get_tenant_services)) -> IndexStatusOut:
    return _status_out(services)


@router.post("/index/cancel")
def cancel_index(services: "TenantServices" = Depends(get_tenant_services)) -> IndexStatusOut:
    """Stop the tenant's active indexing run, if any.

    Cloud has no per-path "remove folder" concept desktop's DELETE /index
    does (one tenant, one Drive folder) -- cancelling is the whole
    capability needed here, not cancel-then-delete. engine.stop() is a real
    drain (WorkerOrchestrator joins every worker thread, so an in-flight VLM
    call finishes before this returns) and a safe no-op if nothing is
    running, same semantics apps/api/routes/indexing.py's DELETE relies on.
    Partial rows from the stopped run are left as-is; the next POST /index
    calls clear_tenant_index() before re-downloading, so nothing needs
    cleaning up here specifically for a cancel.
    """
    services.indexing_engine.stop()
    return _status_out(services)


def _status_out(services: "TenantServices") -> IndexStatusOut:
    status = services.indexing_engine.status()
    return IndexStatusOut(
        counts={str(k): v for k, v in status["counts"].items()},
        enqueued=status["enqueued"],
        discoveryDone=status["discovery_done"],
        active=status["active"],
    )
