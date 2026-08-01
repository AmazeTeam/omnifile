"""GET /drive/status, POST /drive/folder -- connect the user's one Drive
folder by pasted link/id (Milestone 3, revised).

No folder-listing endpoint on purpose: the user pastes a Drive folder URL
or raw id instead of picking from a listed tree. Selecting a folder is
storage only: it does NOT trigger indexing and does NOT touch any
previously indexed data. Only POST /index (routes/index.py) rebuilds the
index, and only when actually called.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from omnifile.apps.api_cloud import drive_client
from omnifile.apps.api_cloud.dependencies import get_config, get_current_user, get_drive_store

if TYPE_CHECKING:
    from omnifile.apps.api_cloud.drive_store import DriveStore
    from omnifile.apps.api_cloud.store import CloudUser
    from omnifile.config.cloud import CloudConfig

logger = logging.getLogger(__name__)

router = APIRouter()


class SelectFolderRequest(BaseModel):
    folderLink: str


class ConnectionOut(BaseModel):
    connected: bool
    folderId: str | None = None
    folderName: str | None = None


def _access_token(
    user: "CloudUser", config: "CloudConfig", drive_store: "DriveStore"
) -> str:
    refresh_token = drive_store.get_refresh_token(user.id)
    if refresh_token is None:
        # Drive scope is requested at sign-in (see auth.py) -- reaching here
        # means the user signed in before Drive scope was added, or consent
        # didn't return a refresh token. Re-signing in resolves it.
        raise HTTPException(
            status_code=400,
            detail="Google Drive isn't connected yet. Sign in again to grant Drive access.",
        )
    try:
        return drive_client.refresh_access_token(
            refresh_token, config.google_client_id, config.google_client_secret
        )
    except drive_client.DriveError as exc:
        logger.exception("Drive token refresh failed for user %s.", user.id)
        raise HTTPException(status_code=502, detail="Couldn't reach Google Drive.") from exc


@router.get("/drive/status")
def drive_status(
    user: "CloudUser" = Depends(get_current_user),
    drive_store: "DriveStore" = Depends(get_drive_store),
) -> ConnectionOut:
    connection = drive_store.get_connection(user.id)
    if connection is None:
        return ConnectionOut(connected=False)
    return ConnectionOut(
        connected=True, folderId=connection.folder_id, folderName=connection.folder_name
    )


@router.post("/drive/folder")
def select_folder(
    payload: SelectFolderRequest,
    user: "CloudUser" = Depends(get_current_user),
    config: "CloudConfig" = Depends(get_config),
    drive_store: "DriveStore" = Depends(get_drive_store),
) -> ConnectionOut:
    folder_id = drive_client.extract_folder_id(payload.folderLink)
    if folder_id is None:
        raise HTTPException(
            status_code=400,
            detail="Couldn't find a folder ID in that link. Paste a Drive folder URL or its ID directly.",
        )

    access_token = _access_token(user, config, drive_store)

    try:
        metadata = drive_client.get_folder_metadata(access_token, folder_id)
    except drive_client.DriveNotFoundError as exc:
        raise HTTPException(
            status_code=400,
            detail="That folder wasn't found, or you don't have access to it.",
        ) from exc
    except drive_client.DriveError as exc:
        logger.exception("Fetching Drive folder metadata failed for user %s.", user.id)
        raise HTTPException(status_code=502, detail="Couldn't reach Google Drive.") from exc

    if metadata.get("mimeType") != drive_client.FOLDER_MIME_TYPE:
        raise HTTPException(status_code=400, detail="That link isn't a folder.")

    drive_store.set_folder(user.id, folder_id, metadata["name"])
    return ConnectionOut(connected=True, folderId=folder_id, folderName=metadata["name"])
