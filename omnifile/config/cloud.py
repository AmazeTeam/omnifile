"""
Cloud API runtime configuration (omnifile/apps/api_cloud).

Purpose:
    Config for the cloud web app only: its own database, Google OAuth app
    credentials, and session cookie tunables. Entirely separate from
    WorkerConfig -- desktop never reads this, and this never reads
    METADATA_DATABASE_URL. Keeps the cloud/desktop process boundary real, not
    just conventional.

Depended on by:
    - omnifile/apps/api_cloud/main.py, auth.py, store.py
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass
class CloudConfig:
    """
    Responsibility:
        Hold tunable parameters for the cloud API process.

    Expected lifecycle:
        Built once at cloud app startup (from env); passed by reference to
        the app's collaborators for the process lifetime.
    """

    # No credentials in source: read from CLOUD_DATABASE_URL at startup, e.g.
    #   postgresql://USER:PASSWORD@localhost:5432/omnifile_cloud
    # Deliberately a separate database from METADATA_DATABASE_URL -- cloud
    # users/sessions never share storage with the desktop-facing store.
    cloud_database_url: str | None = field(
        default_factory=lambda: os.environ.get("CLOUD_DATABASE_URL")
    )

    # Google OAuth app credentials (Google Cloud Console -> Credentials).
    google_client_id: str | None = field(
        default_factory=lambda: os.environ.get("GOOGLE_CLIENT_ID")
    )
    google_client_secret: str | None = field(
        default_factory=lambda: os.environ.get("GOOGLE_CLIENT_SECRET")
    )
    google_redirect_uri: str = field(
        default_factory=lambda: os.environ.get(
            "GOOGLE_REDIRECT_URI", "http://localhost:8001/auth/google/callback"
        )
    )

    # Signs the transient OAuth login-flow state (Starlette SessionMiddleware,
    # required by Authlib to round-trip CSRF state through the Google
    # redirect) -- NOT the app's own session cookie, which is a separate
    # opaque, server-issued token backed by a `sessions` row (see store.py).
    oauth_state_secret: str = field(
        default_factory=lambda: os.environ.get("CLOUD_OAUTH_STATE_SECRET", "dev-not-secret")
    )

    session_cookie_name: str = "omnifile_cloud_session"
    session_ttl_seconds: int = 60 * 60 * 24 * 7  # 7 days

    # Fernet key encrypting each user's Google Drive refresh token at rest
    # (see drive_store.py) -- a long-lived credential granting ongoing Drive
    # access, unlike the short-lived session token above. Generate with:
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    token_encryption_key: str | None = field(
        default_factory=lambda: os.environ.get("CLOUD_TOKEN_ENCRYPTION_KEY")
    )

    # Where the OAuth callback sends the browser after a successful sign-in
    # (auth.py). Defaults to the Vite dev server -- the same origin the CORS
    # allowlist already grants. Override for a packaged/production frontend
    # (a deployed web build, or a Tauri custom-protocol origin) via env.
    frontend_url: str = field(
        default_factory=lambda: os.environ.get("CLOUD_FRONTEND_URL", "http://localhost:1420")
    )
