import os

import pytest

from omnifile.apps.api_cloud.store import CloudUserStore

# No credentials in source. Set CLOUD_DATABASE_URL to your own PostgreSQL
# instance to run these tests, e.g.
#   postgresql://USER:PASSWORD@localhost:5432/omnifile_cloud
# When it is unset the module is skipped so a plain `pytest` still passes.
pytestmark = pytest.mark.skipif(
    not os.environ.get("CLOUD_DATABASE_URL"),
    reason="CLOUD_DATABASE_URL is not set; requires a running PostgreSQL instance",
)


@pytest.fixture
def store() -> CloudUserStore:
    try:
        return CloudUserStore()
    except Exception as exc:
        pytest.skip(f"PostgreSQL unavailable: {exc}")


@pytest.fixture(autouse=True)
def cleanup(store: CloudUserStore) -> None:
    # No delete-by-google-sub helper exists yet (not needed by any real
    # caller) -- tests use a unique google_sub per run so nothing to clean.
    yield


def _unique_sub() -> str:
    import uuid

    return f"test-sub-{uuid.uuid4()}"


def test_upsert_user_by_google_sub_creates_user(store: CloudUserStore) -> None:
    sub = _unique_sub()
    user = store.upsert_user_by_google_sub(
        google_sub=sub, email="alice@example.com", name="Alice", picture="http://pic"
    )
    assert user.google_sub == sub
    assert user.email == "alice@example.com"
    assert user.name == "Alice"
    assert user.picture == "http://pic"


def test_upsert_user_by_google_sub_updates_existing_user(store: CloudUserStore) -> None:
    sub = _unique_sub()
    first = store.upsert_user_by_google_sub(google_sub=sub, email="alice@example.com")
    second = store.upsert_user_by_google_sub(
        google_sub=sub, email="alice+new@example.com", name="Alice B."
    )
    assert second.id == first.id
    assert second.email == "alice+new@example.com"
    assert second.name == "Alice B."


def test_create_session_and_resolve_user(store: CloudUserStore) -> None:
    sub = _unique_sub()
    user = store.upsert_user_by_google_sub(google_sub=sub, email="bob@example.com")

    token = store.create_session(user.id, ttl_seconds=3600)
    resolved = store.get_user_by_session_token(token)

    assert resolved is not None
    assert resolved.id == user.id
    assert resolved.email == "bob@example.com"


def test_get_user_by_session_token_returns_none_for_unknown_token(store: CloudUserStore) -> None:
    assert store.get_user_by_session_token("not-a-real-token") is None


def test_get_user_by_session_token_returns_none_for_expired_session(
    store: CloudUserStore,
) -> None:
    sub = _unique_sub()
    user = store.upsert_user_by_google_sub(google_sub=sub, email="carol@example.com")

    token = store.create_session(user.id, ttl_seconds=-1)  # already expired

    assert store.get_user_by_session_token(token) is None


def test_delete_session_revokes_token(store: CloudUserStore) -> None:
    sub = _unique_sub()
    user = store.upsert_user_by_google_sub(google_sub=sub, email="dave@example.com")
    token = store.create_session(user.id, ttl_seconds=3600)

    store.delete_session(token)

    assert store.get_user_by_session_token(token) is None
