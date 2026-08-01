"""
Cloud users + sessions store (PostgreSQL).

Purpose:
    Persist Google-authenticated users and their login sessions. A cloud-only
    concern -- lives inside apps/api_cloud, not modules/, so the shared
    indexing core never learns about auth, and desktop never imports this.

Session model:
    An opaque, server-issued random token (never a JWT, never client-decodable
    data) backs a `sessions` row. The cookie holds only the raw token; the
    database holds a SHA-256 hash of it (so a leaked DB dump doesn't hand out
    live session tokens) plus which user it belongs to and when it expires.

Depended on by:
    - omnifile/apps/api_cloud/main.py (builds one at startup)
    - omnifile/apps/api_cloud/auth.py (login/callback/me/logout routes)
"""
from __future__ import annotations

import hashlib
import os
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import psycopg
from psycopg.rows import dict_row

_USERS_TABLE = """
    CREATE TABLE IF NOT EXISTS users (
        id UUID PRIMARY KEY,
        google_sub TEXT UNIQUE NOT NULL,
        email TEXT NOT NULL,
        name TEXT,
        picture TEXT,
        created_at TIMESTAMPTZ NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL
    );
"""

_SESSIONS_TABLE = """
    CREATE TABLE IF NOT EXISTS sessions (
        token_hash TEXT PRIMARY KEY,
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        created_at TIMESTAMPTZ NOT NULL,
        expires_at TIMESTAMPTZ NOT NULL
    );
"""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class CloudUser:
    id: str
    google_sub: str
    email: str
    name: str | None
    picture: str | None


class CloudUserStore:
    """PostgreSQL adapter for cloud users + sessions."""

    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = database_url or os.environ["CLOUD_DATABASE_URL"]
        self._ensure_schema()

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(self.database_url, row_factory=dict_row)

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(_USERS_TABLE)
            conn.execute(_SESSIONS_TABLE)
            conn.commit()

    def upsert_user_by_google_sub(
        self,
        *,
        google_sub: str,
        email: str,
        name: str | None = None,
        picture: str | None = None,
    ) -> CloudUser:
        """Create the user on first sign-in; refresh profile fields on every
        later one (Google's `sub` is the permanent identity; email/name/picture
        can change)."""
        now = _utc_now()
        with self._connect() as conn:
            row = conn.execute(
                """
                INSERT INTO users (id, google_sub, email, name, picture, created_at, updated_at)
                VALUES (%(id)s, %(google_sub)s, %(email)s, %(name)s, %(picture)s, %(now)s, %(now)s)
                ON CONFLICT (google_sub) DO UPDATE SET
                    email = EXCLUDED.email,
                    name = EXCLUDED.name,
                    picture = EXCLUDED.picture,
                    updated_at = EXCLUDED.updated_at
                RETURNING id, google_sub, email, name, picture
                """,
                {
                    "id": str(uuid.uuid4()),
                    "google_sub": google_sub,
                    "email": email,
                    "name": name,
                    "picture": picture,
                    "now": now,
                },
            ).fetchone()
            conn.commit()
        return CloudUser(
            id=str(row["id"]),
            google_sub=row["google_sub"],
            email=row["email"],
            name=row["name"],
            picture=row["picture"],
        )

    def create_session(self, user_id: str, ttl_seconds: int) -> str:
        """Issue a new session for ``user_id``; returns the raw token (only
        this call ever sees it -- the store only keeps its hash)."""
        token = secrets.token_urlsafe(32)
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (token_hash, user_id, created_at, expires_at)
                VALUES (%s, %s, %s, %s)
                """,
                (_hash_token(token), user_id, now, now + timedelta(seconds=ttl_seconds)),
            )
            conn.commit()
        return token

    def get_user_by_session_token(self, token: str) -> CloudUser | None:
        """Return the session's user, or None if the token is unknown or expired."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT u.id, u.google_sub, u.email, u.name, u.picture
                FROM sessions s JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = %s AND s.expires_at > %s
                """,
                (_hash_token(token), _utc_now()),
            ).fetchone()
        if row is None:
            return None
        return CloudUser(
            id=str(row["id"]),
            google_sub=row["google_sub"],
            email=row["email"],
            name=row["name"],
            picture=row["picture"],
        )

    def delete_session(self, token: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = %s", (_hash_token(token),))
            conn.commit()
