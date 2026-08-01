"""
Thin Google Drive API v3 REST wrapper (Milestone 3).

Purpose:
    Just enough Drive access for the MVP flow: refresh an access token,
    resolve a pasted folder link/id to real folder metadata (existence +
    access, both proven by one API call), list a folder's files, and
    download/export file content. Plain REST calls via httpx (already a
    `cloud` dependency) -- no google-api-python-client SDK, to keep the
    dependency footprint small.

Folder selection model (revised): the user pastes a Drive folder URL or
raw id rather than picking from a listed folder tree -- no "list all my
folders" call exists in this module on purpose (removed; see HANDOFF.md).

Scope:
    drive.readonly only (see auth.py) -- every call here is read-only by
    construction; nothing in this module can write to or delete Drive
    content.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

import httpx

_TOKEN_URL = "https://oauth2.googleapis.com/token"
_FILES_URL = "https://www.googleapis.com/drive/v3/files"
FOLDER_MIME_TYPE = "application/vnd.google-apps.folder"

# Matches both /drive/folders/<id> and /drive/u/0/folders/<id> -- Drive's
# per-account URL variant.
_FOLDER_URL_RE = re.compile(r"/folders/([a-zA-Z0-9_-]+)")
# A bare id pasted directly, or already extracted -- Drive ids are
# alphanumeric plus -/_ and always reasonably long; this is a sanity check,
# not a cryptographic validation (Drive's own API is the real validator).
_BARE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{10,}$")

# Native Google Workspace files aren't downloadable bytes -- they must be
# exported to a real format first. Mapped to formats the existing extractor
# already supports (modules/extractor/domain/extraction_orchestrator.py's
# EXTRACTORS): no .xlsx extractor exists, so Sheets exports to CSV (first
# sheet/tab only -- a known MVP limitation, not a bug).
EXPORT_MIME_TYPES = {
    "application/vnd.google-apps.document": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".docx",
    ),
    "application/vnd.google-apps.spreadsheet": ("text/csv", ".csv"),
    "application/vnd.google-apps.presentation": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".pptx",
    ),
}

# Extensions the shared pipeline actually consumes -- either the extractor
# (documents) or standalone VLM image analysis (modules/discoverer's own
# whitelist, mirrored here) -- non-Workspace Drive files outside this set are
# skipped rather than downloaded and then failing extraction later. Keep in
# sync with omnifile/modules/discoverer/infrastructure/discoverer.py's
# white_list; that module is the desktop-side source of truth.
SUPPORTED_EXTENSIONS = {
    ".pdf", ".docx", ".ppt", ".pptx", ".txt", ".md", ".csv",
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tiff",
}


class DriveError(RuntimeError):
    """A Drive API call failed (bad/expired token, network error, etc.)."""


class DriveNotFoundError(DriveError):
    """The requested Drive item doesn't exist, or this user has no access to
    it -- Drive's API returns 404 for both cases identically, which is fine:
    either way, the folder link can't be used."""


def extract_folder_id(url_or_id: str) -> str | None:
    """Best-effort: pull a Drive folder id out of a pasted URL, or accept a
    bare id typed/pasted directly. Returns None if nothing recognizable was
    found -- callers turn that into a 400, never a guess."""
    text = url_or_id.strip()
    if not text:
        return None

    match = _FOLDER_URL_RE.search(text)
    if match:
        return match.group(1)

    if "id=" in text:
        query_ids = parse_qs(urlparse(text).query).get("id")
        if query_ids:
            return query_ids[0]

    if _BARE_ID_RE.fullmatch(text):
        return text

    return None


def refresh_access_token(
    refresh_token: str, client_id: str, client_secret: str
) -> str:
    """Exchange a stored refresh token for a fresh, short-lived access token.

    Called before every batch of Drive calls rather than caching the access
    token (~1hr lifetime) -- simpler than tracking expiry, and Drive's quota
    is generous enough at MVP scale for the extra round trip not to matter.
    """
    response = httpx.post(
        _TOKEN_URL,
        data={
            "refresh_token": refresh_token,
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "refresh_token",
        },
        timeout=15.0,
    )
    if response.status_code != 200:
        raise DriveError(f"Token refresh failed: {response.status_code} {response.text}")
    return response.json()["access_token"]


def get_folder_metadata(access_token: str, folder_id: str) -> dict:
    """Fetch {id, name, mimeType} for one Drive item -- both "does it exist"
    and "can this user access it" are answered by whether this call succeeds
    at all (Drive returns 404 for both a missing item and one this token has
    no access to). Callers check mimeType themselves to confirm it's really
    a folder, not some other file type."""
    response = httpx.get(
        f"{_FILES_URL}/{folder_id}",
        headers={"Authorization": f"Bearer {access_token}"},
        params={"fields": "id,name,mimeType"},
        timeout=15.0,
    )
    if response.status_code == 404:
        raise DriveNotFoundError(f"Drive item {folder_id} not found or not accessible.")
    if response.status_code != 200:
        raise DriveError(f"Fetching folder failed: {response.status_code} {response.text}")
    return response.json()


def list_files_in_folder(access_token: str, folder_id: str) -> list[dict]:
    """Direct children of ``folder_id`` only -- not recursive into
    subfolders (MVP simplification). Returns
    [{"id", "name", "mimeType"}, ...]."""
    response = httpx.get(
        _FILES_URL,
        headers={"Authorization": f"Bearer {access_token}"},
        params={
            "q": f"'{folder_id}' in parents and trashed=false",
            "fields": "files(id,name,mimeType)",
            "pageSize": 1000,
        },
        timeout=15.0,
    )
    if response.status_code != 200:
        raise DriveError(f"Listing files failed: {response.status_code} {response.text}")
    return response.json().get("files", [])


def download_file_bytes(access_token: str, file_id: str, mime_type: str) -> tuple[bytes, str]:
    """Return (content, extension) for one Drive file -- exported first if
    it's a native Google Workspace type, downloaded as-is otherwise."""
    if mime_type in EXPORT_MIME_TYPES:
        export_mime, extension = EXPORT_MIME_TYPES[mime_type]
        response = httpx.get(
            f"{_FILES_URL}/{file_id}/export",
            headers={"Authorization": f"Bearer {access_token}"},
            params={"mimeType": export_mime},
            timeout=60.0,
        )
    else:
        response = httpx.get(
            f"{_FILES_URL}/{file_id}",
            headers={"Authorization": f"Bearer {access_token}"},
            params={"alt": "media"},
            timeout=60.0,
        )
        extension = ""  # caller already filtered by the file's own name/extension

    if response.status_code != 200:
        raise DriveError(f"Downloading file {file_id} failed: {response.status_code} {response.text}")
    return response.content, extension
