"""
Local ``.env`` loading (single source of truth).

Purpose:
    Load the repo-root ``.env`` into ``os.environ`` so configuration/secrets
    (notably ``METADATA_DATABASE_URL``) can live in a gitignored file instead of
    being exported by hand every session.

    One helper used by every entry point -- the worker CLI, the scheduler CLI,
    scripts/real_e2e.py, and the pytest root conftest -- so they all resolve the
    same file the same way.

Behavior:
    An already-exported environment variable takes precedence; ``load_dotenv``
    does not override values already present in ``os.environ``. When neither the
    environment nor ``.env`` defines a value, callers fall back to their own
    defaults (and the DB-backed tests skip themselves).
"""
from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

# repo root = two levels up from this file (omnifile/config/env.py -> repo root).
_REPO_ROOT = Path(__file__).resolve().parents[2]


def load_local_env() -> None:
    """Load the repo-root ``.env`` (no-op if the file is absent)."""
    load_dotenv(_REPO_ROOT / ".env")
