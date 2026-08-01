"""
Per-tenant database provisioning (Milestone 2 -- ADR 0002, Option A).

Purpose:
    One PostgreSQL database per signed-in user. Directly modeled on
    modules/benchmark/service.py's dataset_db_name/ensure_dataset_db (one
    database per BEIR dataset) -- same pattern, keyed by user id instead of
    dataset name. Every existing shared-core factory (build_text_indexing_engine,
    build_search_service, build_answer_service) is used completely unchanged;
    this module's only job is producing the right `metadata_database_url` for
    a given user.

Isolation model:
    Physical -- a connection to one tenant's database structurally cannot see
    another's rows. No filter to forget, no shared table to leak across.

Depended on by:
    - omnifile/apps/api_cloud/tenant_services.py (builds tenant-scoped
      indexing/search/answer services from the URL this module returns)
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit

import psycopg
from psycopg import sql

_DB_UNSAFE = re.compile(r"[^a-z0-9_]")


def tenant_db_name(user_id: str) -> str:
    """Deterministic database name for a user -- nothing to store or keep in
    sync; recomputed from user_id every time it's needed."""
    return "omnifile_tenant_" + _DB_UNSAFE.sub("_", str(user_id).lower())


def _swap_db(url: str, dbname: str) -> str:
    return urlunsplit(urlsplit(url)._replace(path=f"/{dbname}"))


# Every table an indexing run writes to, permanent and transient alike
# (modules/shared/postgres_init.py + buffers_init.py). Truncated together,
# not dropped -- schema stays exactly as each store's own _ensure_schema()
# already created it, only the rows are cleared.
_TENANT_INDEX_TABLES = (
    "jobs",
    "metadata_buffer",
    "chunks_buffer",
    "vector_buffer",
    "metadata",
    "chunks",
    "vectors",
)


def clear_tenant_index(database_url: str) -> None:
    """Empty every indexing table in a tenant's database -- called only when
    a new indexing run actually starts (routes/index.py), never on folder
    selection alone. By the time this runs, TenantServices has already been
    built for this user at least once, so every table here is guaranteed to
    already exist (each store's own _ensure_schema() created it)."""
    tables = ", ".join(_TENANT_INDEX_TABLES)
    with psycopg.connect(database_url) as conn:
        conn.execute(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE")
        conn.commit()


def ensure_tenant_database(base_url: str, user_id: str) -> str:
    """Return ``user_id``'s tenant database URL, creating the database (on
    the same PostgreSQL server as ``base_url``) if it doesn't exist yet.

    ``base_url`` is any connection string to that server (CLOUD_DATABASE_URL
    in practice) -- only its host/credentials are reused; the database name
    is swapped out, first to "postgres" (the maintenance connection used to
    run CREATE DATABASE) and then to the tenant's own name for the URL this
    function returns.
    """
    name = tenant_db_name(user_id)
    tenant_url = _swap_db(base_url, name)
    maintenance_url = _swap_db(base_url, "postgres")

    with psycopg.connect(maintenance_url, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (name,)
        ).fetchone()
        if not exists:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))

    return tenant_url
