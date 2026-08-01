"""Pure unit tests for drive_client.py -- httpx mocked, no network, no
database. Verifies the export-mime mapping and error handling, not real
Drive behavior (that's the live verification step)."""
from __future__ import annotations

import pytest

pytest.importorskip("httpx")

import httpx  # noqa: E402

from omnifile.apps.api_cloud import drive_client  # noqa: E402


class _FakeResponse:
    def __init__(self, status_code: int, json_body: dict | None = None, content: bytes = b"", text: str = ""):
        self.status_code = status_code
        self._json_body = json_body or {}
        self.content = content
        self.text = text

    def json(self):
        return self._json_body


def test_refresh_access_token_returns_access_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        httpx, "post", lambda *a, **k: _FakeResponse(200, {"access_token": "abc123"})
    )
    assert drive_client.refresh_access_token("refresh", "id", "secret") == "abc123"


def test_refresh_access_token_raises_drive_error_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _FakeResponse(400, text="bad request"))
    with pytest.raises(drive_client.DriveError):
        drive_client.refresh_access_token("refresh", "id", "secret")


@pytest.mark.parametrize(
    "url_or_id,expected",
    [
        ("https://drive.google.com/drive/folders/1AbC-XyZ_123", "1AbC-XyZ_123"),
        ("https://drive.google.com/drive/folders/1AbC-XyZ_123?usp=sharing", "1AbC-XyZ_123"),
        ("https://drive.google.com/drive/u/0/folders/1AbC-XyZ_123", "1AbC-XyZ_123"),
        ("https://drive.google.com/open?id=1AbC-XyZ_123", "1AbC-XyZ_123"),
        ("1AbC-XyZ_123456789", "1AbC-XyZ_123456789"),  # bare id, pasted directly
        ("  1AbC-XyZ_123456789  ", "1AbC-XyZ_123456789"),  # whitespace tolerated
    ],
)
def test_extract_folder_id_recognized_forms(url_or_id: str, expected: str) -> None:
    assert drive_client.extract_folder_id(url_or_id) == expected


@pytest.mark.parametrize(
    "garbage",
    ["", "   ", "not a link at all", "https://example.com/nope", "short"],
)
def test_extract_folder_id_returns_none_for_unrecognized_input(garbage: str) -> None:
    assert drive_client.extract_folder_id(garbage) is None


def test_get_folder_metadata_returns_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        httpx,
        "get",
        lambda *a, **k: _FakeResponse(
            200, {"id": "1AbC", "name": "Reports", "mimeType": "application/vnd.google-apps.folder"}
        ),
    )
    metadata = drive_client.get_folder_metadata("token", "1AbC")
    assert metadata["name"] == "Reports"
    assert metadata["mimeType"] == "application/vnd.google-apps.folder"


def test_get_folder_metadata_raises_not_found_on_404(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx, "get", lambda *a, **k: _FakeResponse(404, text="not found"))
    with pytest.raises(drive_client.DriveNotFoundError):
        drive_client.get_folder_metadata("token", "missing-id")


def test_get_folder_metadata_raises_drive_error_on_other_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(httpx, "get", lambda *a, **k: _FakeResponse(500, text="server error"))
    with pytest.raises(drive_client.DriveError):
        drive_client.get_folder_metadata("token", "some-id")


def test_list_files_in_folder_returns_files_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        httpx,
        "get",
        lambda *a, **k: _FakeResponse(
            200, {"files": [{"id": "f1", "name": "doc.pdf", "mimeType": "application/pdf"}]}
        ),
    )
    files = drive_client.list_files_in_folder("token", "folder-id")
    assert files == [{"id": "f1", "name": "doc.pdf", "mimeType": "application/pdf"}]


def test_download_file_bytes_exports_native_google_doc(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = {}

    def fake_get(url, headers=None, params=None, timeout=None):
        seen["url"] = url
        seen["params"] = params
        return _FakeResponse(200, content=b"docx-bytes")

    monkeypatch.setattr(httpx, "get", fake_get)
    content, extension = drive_client.download_file_bytes(
        "token", "doc-id", "application/vnd.google-apps.document"
    )
    assert content == b"docx-bytes"
    assert extension == ".docx"
    assert seen["url"].endswith("/doc-id/export")
    assert "wordprocessingml" in seen["params"]["mimeType"]


def test_download_file_bytes_downloads_regular_file_as_media(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = {}

    def fake_get(url, headers=None, params=None, timeout=None):
        seen["url"] = url
        seen["params"] = params
        return _FakeResponse(200, content=b"pdf-bytes")

    monkeypatch.setattr(httpx, "get", fake_get)
    content, extension = drive_client.download_file_bytes("token", "file-id", "application/pdf")
    assert content == b"pdf-bytes"
    assert extension == ""
    assert seen["params"] == {"alt": "media"}
    assert not seen["url"].endswith("/export")


def test_download_file_bytes_raises_drive_error_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx, "get", lambda *a, **k: _FakeResponse(404, text="not found"))
    with pytest.raises(drive_client.DriveError):
        drive_client.download_file_bytes("token", "missing-id", "application/pdf")
