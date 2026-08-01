"""
Drive connection storage: one Google account's refresh token + one selected
folder, per user (Milestone 3 -- ADR 0002's tenant model extended to Drive).

Purpose:
    Persist what auth.py's callback captures (the Drive refresh token) and
    what routes/drive.py's folder-selection endpoint records (which single
    folder this user has chosen), encrypted at rest. A cloud-only concern --
    lives beside store.py (identity/sessions), not inside it: distinct
    schema, distinct responsibility (encryption, not identity), same
    database (CLOUD_DATABASE_URL).

Why encrypt the refresh token:
    Unlike the session token (store.py), a Drive refresh token is a
    long-lived credential that grants ongoing read access to the user's
    Drive. A leaked plaintext copy in a database dump would keep working
    until manually revoked; Fernet encryption means a dump alone isn't
    enough -- the key (CLOUD_TOKEN_ENCRYPTION_KEY) is needed too, and never
    lives in the same place as the data.

One folder per user (MVP): `drive_connections` has one row per user_id,
upserted on every folder selection -- selecting a new folder simply
overwrites which one is remembered. It does NOT touch any indexed data by
itself (see routes/index.py: the index is only rebuilt when indexing
actually starts, not on selection).

Depended on by:
    - omnifile/apps/api_cloud/auth.py (stores the refresh token after consent)
    - omnifile/apps/api_cloud/routes/drive.py (folder selection)
    - omnifile/apps/api_cloud/routes/index.py (reads the refresh token + folder to index)
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone

import psycopg
from cryptography.fernet import Fernet
from psycopg.rows import dict_row

_DRIVE_CONNECTIONS_TABLE = """
    CREATE TABLE IF NOT EXISTS drive_connections (
        user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        refresh_token_encrypted TEXT NOT NULL,
        folder_id TEXT,
        folder_name TEXT,
        connected_at TIMESTAMPTZ NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL
    );
"""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class DriveConnection:
    user_id: str
    folder_id: str | None
    folder_name: str | None


class DriveStore:
    """PostgreSQL adapter for Drive refresh tokens + folder selection.

    Lives in the same CLOUD_DATABASE_URL database as CloudUserStore's
    users/sessions tables (FKs to `users`), but is a distinct class/table --
    identity and Drive-connection are different concerns.
    """

    def __init__(self, database_url: str | None = None, encryption_key: str | None = None) -> None:
        self.database_url = database_url or os.environ["CLOUD_DATABASE_URL"]
        key = encryption_key or os.environ["CLOUD_TOKEN_ENCRYPTION_KEY"]
        self._fernet = Fernet(key.encode() if isinstance(key, str) else key)
        self._ensure_schema()

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(self.database_url, row_factory=dict_row)

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(_DRIVE_CONNECTIONS_TABLE)
            conn.commit()

    def save_refresh_token(self, user_id: str, refresh_token: str) -> None:
        """Encrypt and upsert ``refresh_token`` for ``user_id``. Never stores
        the plaintext token; never logs it (callers must not log it either)."""
        encrypted = self._fernet.encrypt(refresh_token.encode()).decode()
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO drive_connections (user_id, refresh_token_encrypted, connected_at, updated_at)
                VALUES (%(user_id)s, %(token)s, %(now)s, %(now)s)
                ON CONFLICT (user_id) DO UPDATE SET
                    refresh_token_encrypted = EXCLUDED.refresh_token_encrypted,
                    updated_at = EXCLUDED.updated_at
                """,
                {"user_id": user_id, "token": encrypted, "now": now},
            )
            conn.commit()

    def get_refresh_token(self, user_id: str) -> str | None:
        """Decrypt and return the stored refresh token, or None if the user
        hasn't completed Drive consent yet."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT refresh_token_encrypted FROM drive_connections WHERE user_id = %s",
                (user_id,),
            ).fetchone()
        if row is None:
            return None
        return self._fernet.decrypt(row["refresh_token_encrypted"].encode()).decode()

    def set_folder(self, user_id: str, folder_id: str, folder_name: str) -> None:
        """Record the single folder this user has selected. Storage only --
        does not touch any indexed data (see routes/index.py)."""
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE drive_connections
                SET folder_id = %(folder_id)s, folder_name = %(folder_name)s, updated_at = %(now)s
                WHERE user_id = %(user_id)s
                """,
                {
                    "user_id": user_id,
                    "folder_id": folder_id,
                    "folder_name": folder_name,
                    "now": now,
                },
            )
            conn.commit()

    def get_connection(self, user_id: str) -> DriveConnection | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT user_id, folder_id, folder_name FROM drive_connections WHERE user_id = %s",
                (user_id,),
            ).fetchone()
        if row is None:
            return None
        return DriveConnection(
            user_id=str(row["user_id"]), folder_id=row["folder_id"], folder_name=row["folder_name"]
        )
