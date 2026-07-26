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
    ``.env`` is authoritative: it overrides variables already present in
    ``os.environ`` (``override=True``). Every entry point calls this at startup,
    so editing ``.env`` and restarting picks the new values up -- without this,
    a variable exported once in a shell silently shadows the file for that whole
    session, which is invisible and easy to lose hours to (observed live: a
    stale single-key ``GROQ_API_KEYS`` kept winning over an edited ``.env``).
    When neither the environment nor ``.env`` defines a value, callers fall back
    to their own defaults (and the DB-backed tests skip themselves).

    The trade-off is deliberate and matters for deployment: a ``.env`` file
    present in a container now beats real injected secrets. Cloud/production
    deployments must therefore ship WITHOUT a ``.env`` file rather than relying
    on env-var precedence to shadow one.
"""
from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

# repo root = two levels up from this file (omnifile/config/env.py -> repo root).
_REPO_ROOT = Path(__file__).resolve().parents[2]


def load_local_env() -> None:
    """Load the repo-root ``.env`` (no-op if the file is absent)."""
    load_dotenv(_REPO_ROOT / ".env", override=True)
