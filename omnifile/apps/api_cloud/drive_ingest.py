"""
Drive folder -> temp local directory (Milestone 3).

Purpose:
    The ONLY Drive-specific step in the whole indexing flow. Downloads a
    Drive folder's files into a plain local directory, then hands that
    directory to the existing, completely unmodified
    TenantServices.indexing_engine -- discovery/extraction/chunking/
    embedding/storage never learn Drive exists. This is what "download-then-
    index" (ADR-equivalent decision, see the Milestone 3 execution plan)
    means concretely.

Not recursive: only direct children of the selected folder are pulled in --
matches drive_client.list_files_in_folder's scope (MVP simplification).
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from omnifile.apps.api_cloud import drive_client

logger = logging.getLogger(__name__)

_UNSAFE_FILENAME = re.compile(r"[^A-Za-z0-9._ -]")


def _safe_name(name: str) -> str:
    return _UNSAFE_FILENAME.sub("_", name) or "untitled"


def ingest_drive_folder(access_token: str, folder_id: str, dest_dir: Path) -> int:
    """Download every supported file directly inside ``folder_id`` into
    ``dest_dir``. Returns how many files were written.

    Native Google Workspace files (Docs/Sheets/Slides) are exported to a
    format the shared extractor supports; standalone image files pass through
    unchanged for the shared pipeline's VLM image analysis; anything else is
    skipped if its extension is in neither set (zips, unsupported native
    types like Forms/Sites, etc.) -- downloading them would just fail
    extraction later for no benefit.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    files = drive_client.list_files_in_folder(access_token, folder_id)

    written = 0
    for entry in files:
        file_id, name, mime_type = entry["id"], entry["name"], entry["mimeType"]

        if mime_type == "application/vnd.google-apps.folder":
            continue  # not recursive -- subfolders are skipped, not descended into

        is_exportable_native = mime_type in drive_client.EXPORT_MIME_TYPES
        if not is_exportable_native and Path(name).suffix.lower() not in drive_client.SUPPORTED_EXTENSIONS:
            logger.info("Skipping unsupported Drive file: %s (%s)", name, mime_type)
            continue

        try:
            content, export_extension = drive_client.download_file_bytes(access_token, file_id, mime_type)
        except drive_client.DriveError:
            logger.exception("Failed to download Drive file %s (%s); skipping.", name, file_id)
            continue

        base_name = _safe_name(name)
        extension = export_extension or Path(base_name).suffix or ""
        if export_extension and Path(base_name).suffix.lower() != export_extension:
            base_name = f"{base_name}{export_extension}"

        target = dest_dir / base_name
        if target.exists():
            target = dest_dir / f"{Path(base_name).stem}_{file_id}{Path(base_name).suffix}"

        target.write_bytes(content)
        written += 1

    logger.info("Downloaded %d file(s) from Drive folder %s into %s.", written, folder_id, dest_dir)
    return written
