"""Route-level tests for apps/api_cloud/routes/settings.py -- the per-tenant
cloud equivalent of desktop's Settings AI section. Same client/sign-in
fixture pattern as test_drive_routes.py; real TenantServiceRegistry
underneath (a real embedding model load on first request per tenant, same
cost documented there)."""
from __future__ import annotations

import os
import uuid

import pytest

pytest.importorskip("authlib")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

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


def _sign_in(client: TestClient) -> dict:
    sub = f"settings-route-test-{uuid.uuid4()}"

    async def fake_authorize_access_token(request, **kwargs):
        return {
            "access_token": "fake",
            "userinfo": {"sub": sub, "email": f"{sub}@example.com", "name": "Settings Route Test"},
        }

    client.app.state.oauth.google.authorize_access_token = fake_authorize_access_token
    client.get("/auth/google/callback", follow_redirects=False)
    return {"sub": sub}


def test_get_settings_requires_auth(client: TestClient) -> None:
    response = client.get("/settings")
    assert response.status_code == 401


def test_get_settings_returns_groq_defaults_for_a_fresh_tenant(client: TestClient) -> None:
    _sign_in(client)
    response = client.get("/settings")
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "groq"
    assert body["model"] == "llama-3.3-70b-versatile"
    assert body["defaultTopK"] == 10


def test_post_settings_updates_default_top_k_and_persists_for_the_tenant(
    client: TestClient,
) -> None:
    _sign_in(client)
    response = client.post("/settings", json={"defaultTopK": 25})
    assert response.status_code == 200
    assert response.json()["defaultTopK"] == 25

    # Reflected on a later GET -- proves this mutated the tenant's own
    # cached TenantServices.retrieval_config, not a throwaway per-request copy.
    assert client.get("/settings").json()["defaultTopK"] == 25


def test_post_settings_switching_provider_resets_to_that_providers_defaults(
    client: TestClient,
) -> None:
    _sign_in(client)
    response = client.post("/settings", json={"provider": "ollama"})
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "ollama"
    assert body["model"] == "llama3.1"
    assert body["baseUrl"] == "http://localhost:11434/v1"


# No separate cross-tenant isolation test here: each field added by this
# route lives on TenantServices, and TenantServiceRegistry already gives
# each user a structurally separate TenantServices instance (proven by
# test_cloud_tenant_isolation.py for the same registry) -- there's nothing
# settings-specific left to prove that a second real tenant (a second
# embedding-model load in this process) would add, and doing so reliably
# triggers this environment's documented native access-violation under
# Python 3.14 on a second sentence-transformers load in one process (see
# apps/api_cloud/HANDOFF.md's "Known issues").
