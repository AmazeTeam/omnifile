"""Route-level tests for the Drive endpoints (Milestone 3) -- Google OAuth
exchange and drive_client calls both mocked (no real network), real
CloudUserStore/DriveStore/TenantServiceRegistry underneath.

Signing in reuses the exact pattern from test_cloud_auth_routes.py: mock
only `authorize_access_token`, let the rest of the real callback code run
(user upsert, session cookie, and now also the Drive refresh-token save).
"""
from __future__ import annotations

import os
import uuid

import pytest

pytest.importorskip("authlib")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from omnifile.apps.api_cloud import drive_client  # noqa: E402
from omnifile.apps.api_cloud.main import create_app  # noqa: E402
from omnifile.config.cloud import CloudConfig  # noqa: E402

pytestmark = pytest.mark.skipif(
    not os.environ.get("CLOUD_DATABASE_URL"),
    reason="CLOUD_DATABASE_URL is not set; requires a running PostgreSQL instance",
)


@pytest.fixture
def client() -> TestClient:
    from cryptography.fernet import Fernet

    config = CloudConfig(
        cloud_database_url=os.environ["CLOUD_DATABASE_URL"],
        google_client_id="test-client-id",
        google_client_secret="test-client-secret",
        oauth_state_secret="test-oauth-state-secret",
        token_encryption_key=Fernet.generate_key().decode(),
    )
    app = create_app(config)
    with TestClient(app, base_url="https://testserver") as test_client:
        try:
            test_client.get("/health")
        except Exception as exc:
            pytest.skip(f"PostgreSQL unavailable: {exc}")
        yield test_client


def _sign_in(client: TestClient, refresh_token: str | None = "fake-refresh-token") -> dict:
    """Signs the TestClient's session in as a fresh user, capturing a fake
    Drive refresh token the same way a real consent grant would."""
    sub = f"drive-route-test-{uuid.uuid4()}"

    async def fake_authorize_access_token(request, **kwargs):
        token = {
            "access_token": "fake",
            "userinfo": {"sub": sub, "email": f"{sub}@example.com", "name": "Route Test"},
        }
        if refresh_token:
            token["refresh_token"] = refresh_token
        return token

    client.app.state.oauth.google.authorize_access_token = fake_authorize_access_token
    client.get("/auth/google/callback", follow_redirects=False)
    return {"sub": sub}


def test_drive_status_not_connected_before_sign_in(client: TestClient) -> None:
    response = client.get("/drive/status")
    assert response.status_code == 401


def test_select_folder_400_when_drive_not_connected(client: TestClient) -> None:
    _sign_in(client, refresh_token=None)  # signs in without granting a refresh token
    response = client.post("/drive/folder", json={"folderLink": "1AbC-XyZ_123456789"})
    assert response.status_code == 400


def test_select_folder_400_for_unparseable_link(client: TestClient) -> None:
    _sign_in(client)
    response = client.post("/drive/folder", json={"folderLink": "not a real link"})
    assert response.status_code == 400
    assert "Couldn't find a folder ID" in response.json()["detail"]


def test_select_folder_400_when_folder_not_found_or_inaccessible(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sign_in(client)
    monkeypatch.setattr(drive_client, "refresh_access_token", lambda *a, **k: "fake-access-token")

    def fake_get_folder_metadata(token, folder_id):
        raise drive_client.DriveNotFoundError("nope")

    monkeypatch.setattr(drive_client, "get_folder_metadata", fake_get_folder_metadata)

    response = client.post(
        "/drive/folder", json={"folderLink": "https://drive.google.com/drive/folders/1AbC-XyZ_123"}
    )

    assert response.status_code == 400
    assert "wasn't found" in response.json()["detail"]


def test_select_folder_400_when_link_is_not_a_folder(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sign_in(client)
    monkeypatch.setattr(drive_client, "refresh_access_token", lambda *a, **k: "fake-access-token")
    monkeypatch.setattr(
        drive_client,
        "get_folder_metadata",
        lambda token, folder_id: {"id": folder_id, "name": "report.pdf", "mimeType": "application/pdf"},
    )

    response = client.post(
        "/drive/folder", json={"folderLink": "https://drive.google.com/drive/folders/1AbC-XyZ_123"}
    )

    assert response.status_code == 400
    assert "isn't a folder" in response.json()["detail"]


def test_select_folder_then_status_reflects_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sign_in(client)
    monkeypatch.setattr(drive_client, "refresh_access_token", lambda *a, **k: "fake-access-token")
    monkeypatch.setattr(
        drive_client,
        "get_folder_metadata",
        lambda token, folder_id: {
            "id": folder_id,
            "name": "Q4 Reports",
            "mimeType": drive_client.FOLDER_MIME_TYPE,
        },
    )

    select_response = client.post(
        "/drive/folder", json={"folderLink": "https://drive.google.com/drive/folders/folder-42"}
    )
    assert select_response.status_code == 200
    assert select_response.json() == {
        "connected": True,
        "folderId": "folder-42",
        "folderName": "Q4 Reports",
    }

    status_response = client.get("/drive/status")
    assert status_response.json() == {
        "connected": True,
        "folderId": "folder-42",
        "folderName": "Q4 Reports",
    }


def test_selecting_a_folder_does_not_start_indexing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Acceptance requirement: folder selection is storage only."""
    started = []
    monkeypatch.setattr(
        "omnifile.apps.api_cloud.drive_ingest.ingest_drive_folder",
        lambda *a, **k: started.append(True),
    )
    monkeypatch.setattr(drive_client, "refresh_access_token", lambda *a, **k: "fake-access-token")
    monkeypatch.setattr(
        drive_client,
        "get_folder_metadata",
        lambda token, folder_id: {
            "id": folder_id,
            "name": "Docs",
            "mimeType": drive_client.FOLDER_MIME_TYPE,
        },
    )

    _sign_in(client)
    client.post("/drive/folder", json={"folderLink": "folder-1-long-enough-id"})

    assert started == []


def test_index_400_when_no_folder_selected(client: TestClient) -> None:
    """Reaching this 400 still resolves get_tenant_services (builds a real
    tenant DB + loads the embedding model, ~1-2 min the first time) --
    FastAPI resolves all route dependencies before the handler body runs,
    same cost as Milestone 2's isolation tests."""
    _sign_in(client)
    response = client.post("/index")
    assert response.status_code == 400
    assert "No Drive folder selected" in response.json()["detail"]


def test_index_cancel_is_a_safe_noop_when_nothing_is_running(client: TestClient) -> None:
    """No active run, no folder even selected -- engine.stop() must still
    succeed and report active: False, mirroring desktop's DELETE /index
    relying on stop() being a safe no-op."""
    _sign_in(client)
    response = client.post("/index/cancel")
    assert response.status_code == 200
    assert response.json()["active"] is False


def test_organize_400_when_nothing_indexed_yet(client: TestClient) -> None:
    """No POST /index has ever run for this tenant, so
    TenantServices.last_drive_temp_dir is still None -- /organize must
    refuse rather than analyze a folder that doesn't exist."""
    _sign_in(client)
    response = client.post("/organize")
    assert response.status_code == 400
    assert "Index the connected Drive folder first" in response.json()["detail"]
