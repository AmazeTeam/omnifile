"""Pure unit tests for drive_ingest.py -- drive_client mocked, no network,
no database. Verifies which files get written/skipped, not real Drive
behavior."""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("httpx")

from omnifile.apps.api_cloud import drive_client, drive_ingest  # noqa: E402


def test_ingest_downloads_supported_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        drive_client,
        "list_files_in_folder",
        lambda token, folder_id: [
            {"id": "f1", "name": "report.pdf", "mimeType": "application/pdf"},
            {"id": "f2", "name": "Meeting Notes", "mimeType": "application/vnd.google-apps.document"},
        ],
    )

    def fake_download(token, file_id, mime_type):
        if mime_type == "application/vnd.google-apps.document":
            return b"exported-docx", ".docx"
        return b"pdf-bytes", ""

    monkeypatch.setattr(drive_client, "download_file_bytes", fake_download)

    dest = tmp_path / "out"
    written = drive_ingest.ingest_drive_folder("token", "folder-id", dest)

    assert written == 2
    assert (dest / "report.pdf").read_bytes() == b"pdf-bytes"
    assert (dest / "Meeting Notes.docx").read_bytes() == b"exported-docx"


def test_ingest_skips_unsupported_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        drive_client,
        "list_files_in_folder",
        lambda token, folder_id: [
            {"id": "f1", "name": "archive.zip", "mimeType": "application/zip"},
            {"id": "f2", "name": "Subfolder", "mimeType": "application/vnd.google-apps.folder"},
        ],
    )
    monkeypatch.setattr(
        drive_client,
        "download_file_bytes",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not be called")),
    )

    dest = tmp_path / "out"
    written = drive_ingest.ingest_drive_folder("token", "folder-id", dest)

    assert written == 0
    assert list(dest.iterdir()) == []


def test_ingest_downloads_standalone_images(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Standalone image files feed the shared pipeline's VLM image analysis,
    same as a local folder's images -- they must not be filtered out here."""
    monkeypatch.setattr(
        drive_client,
        "list_files_in_folder",
        lambda token, folder_id: [
            {"id": "f1", "name": "photo.jpg", "mimeType": "image/jpeg"},
            {"id": "f2", "name": "diagram.png", "mimeType": "image/png"},
        ],
    )
    monkeypatch.setattr(
        drive_client, "download_file_bytes", lambda token, file_id, mime_type: (b"image-bytes", "")
    )

    dest = tmp_path / "out"
    written = drive_ingest.ingest_drive_folder("token", "folder-id", dest)

    assert written == 2
    assert (dest / "photo.jpg").read_bytes() == b"image-bytes"
    assert (dest / "diagram.png").read_bytes() == b"image-bytes"


def test_ingest_continues_after_a_download_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        drive_client,
        "list_files_in_folder",
        lambda token, folder_id: [
            {"id": "bad", "name": "broken.pdf", "mimeType": "application/pdf"},
            {"id": "good", "name": "ok.pdf", "mimeType": "application/pdf"},
        ],
    )

    def fake_download(token, file_id, mime_type):
        if file_id == "bad":
            raise drive_client.DriveError("boom")
        return b"ok-bytes", ""

    monkeypatch.setattr(drive_client, "download_file_bytes", fake_download)

    dest = tmp_path / "out"
    written = drive_ingest.ingest_drive_folder("token", "folder-id", dest)

    assert written == 1
    assert (dest / "ok.pdf").read_bytes() == b"ok-bytes"
    assert not (dest / "broken.pdf").exists()
