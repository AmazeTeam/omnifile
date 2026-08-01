import os

import pytest

# Skips collection entirely (not just execution) if the `cloud` extra isn't
# installed, so a base `pip install -e .` + `pytest` never breaks on this file.
pytest.importorskip("authlib")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from omnifile.apps.api_cloud.main import create_app  # noqa: E402
from omnifile.config.cloud import CloudConfig  # noqa: E402

# No credentials in source. Same CLOUD_DATABASE_URL as test_cloud_store.py --
# these routes write real user/session rows via CloudUserStore.
pytestmark = pytest.mark.skipif(
    not os.environ.get("CLOUD_DATABASE_URL"),
    reason="CLOUD_DATABASE_URL is not set; requires a running PostgreSQL instance",
)


def _fake_userinfo() -> dict:
    import uuid

    return {
        "sub": f"test-sub-{uuid.uuid4()}",
        "email": "route-test@example.com",
        "name": "Route Test",
        "picture": "http://pic",
    }


@pytest.fixture
def client() -> TestClient:
    from cryptography.fernet import Fernet

    config = CloudConfig(
        cloud_database_url=os.environ["CLOUD_DATABASE_URL"],
        google_client_id="test-client-id",
        google_client_secret="test-client-secret",
        oauth_state_secret="test-oauth-state-secret",
        # Required since Milestone 3: lifespan always builds a DriveStore now,
        # which always needs a Fernet key, even for tests that only touch auth.
        token_encryption_key=Fernet.generate_key().decode(),
    )
    app = create_app(config)
    # https base_url (not http): a Secure cookie (set in auth.py) is only
    # stored/replayed by httpx's cookie jar over https -- this is a local
    # ASGI test transport, no real TLS involved, just satisfies that check.
    with TestClient(app, base_url="https://testserver") as test_client:
        try:
            test_client.get("/health")
        except Exception as exc:
            pytest.skip(f"PostgreSQL unavailable: {exc}")
        yield test_client


def test_login_redirects_to_google(client: TestClient) -> None:
    response = client.get("/auth/google/login", follow_redirects=False)

    assert response.status_code in (302, 307)
    location = response.headers["location"]
    assert location.startswith("https://accounts.google.com/o/oauth2/v2/auth")
    assert "client_id=test-client-id" in location
    assert "scope=openid" in location


def test_me_without_session_is_unauthorized(client: TestClient) -> None:
    response = client.get("/me")
    assert response.status_code == 401


def test_callback_sets_session_and_me_returns_user(client: TestClient) -> None:
    userinfo = _fake_userinfo()

    async def fake_authorize_access_token(request, **kwargs):
        return {"access_token": "fake-token", "userinfo": userinfo}

    client.app.state.oauth.google.authorize_access_token = fake_authorize_access_token

    callback_response = client.get("/auth/google/callback", follow_redirects=False)
    assert callback_response.status_code in (302, 307)
    # Redirects to the real frontend's Settings page (config.frontend_url,
    # default the Vite dev server) -- not apps/api_cloud's own "/" (that's
    # web.py's backend-debug page now, not a login destination).
    assert callback_response.headers["location"] == "http://localhost:1420/#/settings"
    assert client.cookies.get("omnifile_cloud_session") is not None

    me_response = client.get("/me")
    assert me_response.status_code == 200
    body = me_response.json()
    assert body["email"] == userinfo["email"]
    assert body["name"] == userinfo["name"]


def test_logout_clears_session(client: TestClient) -> None:
    userinfo = _fake_userinfo()

    async def fake_authorize_access_token(request, **kwargs):
        return {"access_token": "fake-token", "userinfo": userinfo}

    client.app.state.oauth.google.authorize_access_token = fake_authorize_access_token
    client.get("/auth/google/callback", follow_redirects=False)
    assert client.get("/me").status_code == 200

    logout_response = client.post("/auth/logout")
    assert logout_response.status_code == 200
    assert logout_response.json() == {"loggedOut": True}

    assert client.get("/me").status_code == 401
