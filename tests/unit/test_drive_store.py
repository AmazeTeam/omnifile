import os
import uuid

import pytest

pytest.importorskip("cryptography")

from cryptography.fernet import Fernet  # noqa: E402

from omnifile.apps.api_cloud.drive_store import DriveStore  # noqa: E402
from omnifile.apps.api_cloud.store import CloudUserStore  # noqa: E402

# No credentials in source. Same CLOUD_DATABASE_URL as the other cloud tests.
pytestmark = pytest.mark.skipif(
    not os.environ.get("CLOUD_DATABASE_URL"),
    reason="CLOUD_DATABASE_URL is not set; requires a running PostgreSQL instance",
)


@pytest.fixture
def encryption_key() -> str:
    return Fernet.generate_key().decode()


@pytest.fixture
def drive_store(encryption_key: str) -> DriveStore:
    try:
        return DriveStore(os.environ["CLOUD_DATABASE_URL"], encryption_key)
    except Exception as exc:
        pytest.skip(f"PostgreSQL unavailable: {exc}")


@pytest.fixture
def user_id() -> str:
    """A real users row -- drive_connections.user_id has a FK to users(id)."""
    store = CloudUserStore(os.environ["CLOUD_DATABASE_URL"])
    user = store.upsert_user_by_google_sub(
        google_sub=f"drive-test-sub-{uuid.uuid4()}", email="drivetest@example.com"
    )
    return user.id


def test_save_and_get_refresh_token_roundtrips(drive_store: DriveStore, user_id: str) -> None:
    drive_store.save_refresh_token(user_id, "real-refresh-token-value")
    assert drive_store.get_refresh_token(user_id) == "real-refresh-token-value"


def test_refresh_token_is_encrypted_at_rest(
    drive_store: DriveStore, user_id: str
) -> None:
    """The stored value must never be the plaintext token -- this is the
    entire point of encrypting it."""
    import psycopg

    drive_store.save_refresh_token(user_id, "super-secret-token")
    with psycopg.connect(os.environ["CLOUD_DATABASE_URL"]) as conn:
        row = conn.execute(
            "SELECT refresh_token_encrypted FROM drive_connections WHERE user_id = %s",
            (user_id,),
        ).fetchone()
    assert "super-secret-token" not in row[0]


def test_get_refresh_token_returns_none_for_unconnected_user(
    drive_store: DriveStore, user_id: str
) -> None:
    assert drive_store.get_refresh_token(user_id) is None


def test_save_refresh_token_upserts_on_repeat_login(drive_store: DriveStore, user_id: str) -> None:
    drive_store.save_refresh_token(user_id, "first-token")
    drive_store.save_refresh_token(user_id, "second-token")
    assert drive_store.get_refresh_token(user_id) == "second-token"


def test_set_folder_and_get_connection(drive_store: DriveStore, user_id: str) -> None:
    drive_store.save_refresh_token(user_id, "token")
    drive_store.set_folder(user_id, "folder-123", "My Reports")

    connection = drive_store.get_connection(user_id)

    assert connection is not None
    assert connection.folder_id == "folder-123"
    assert connection.folder_name == "My Reports"


def test_selecting_a_new_folder_replaces_the_previous_one(
    drive_store: DriveStore, user_id: str
) -> None:
    drive_store.save_refresh_token(user_id, "token")
    drive_store.set_folder(user_id, "folder-1", "First")
    drive_store.set_folder(user_id, "folder-2", "Second")

    connection = drive_store.get_connection(user_id)

    assert connection.folder_id == "folder-2"
    assert connection.folder_name == "Second"


def test_get_connection_returns_none_before_any_consent(
    drive_store: DriveStore, user_id: str
) -> None:
    assert drive_store.get_connection(user_id) is None


def test_different_keys_cannot_decrypt_each_others_tokens(user_id: str) -> None:
    key_a, key_b = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    store_a = DriveStore(os.environ["CLOUD_DATABASE_URL"], key_a)
    store_a.save_refresh_token(user_id, "token-encrypted-with-key-a")

    store_b = DriveStore(os.environ["CLOUD_DATABASE_URL"], key_b)
    with pytest.raises(Exception):
        store_b.get_refresh_token(user_id)
