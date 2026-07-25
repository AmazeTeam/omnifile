# ADR 0002 — Milestone 2: Cloud user isolation without a user-aware shared core

**Status:** Proposed — options analysis only. Not implemented.

## Objective

Let a signed-in cloud user index a folder and run Search/Ask over *only*
their own documents, reusing the existing local indexing/retrieval/
generation code as-is, without teaching that code about users, tenants, or
auth.

## Priorities (as given, in order)

1. Correct tenant isolation
2. Maximum reuse of the existing local core
3. Minimal duplication
4. Simple implementation and debugging
5. Easy path to Google Drive ingestion (later milestone)
6. No unnecessary distributed services yet

## Options considered

### Option A — One PostgreSQL database per user

Each user gets their own database (`omnifile_tenant_<user_id>`), created on
first use. A per-request `WorkerConfig`/`RetrievalConfig` is built pointing
`metadata_database_url` at that database. Every existing shared-core call
(`build_text_indexing_engine`, `build_search_service`, `build_answer_service`)
is used completely unchanged — the database URL is the only thing that
varies per user.

**This is not a new pattern for this codebase** — it's exactly what
`modules/benchmark/service.py` already does per BEIR dataset
(`ensure_dataset_db`/`dataset_db_name`, one database per dataset, auto-created,
auto-isolated). Milestone 2 would add the same helper shaped around a user
id instead of a dataset name.

- Isolation: physical — a connection to one tenant's database structurally
  cannot see another's rows. No filter to forget.
- Reuse: total — zero lines changed in `modules/` or `config/{worker,
  retrieval,generation}.py`.
- Duplication: near zero — one new ~20-line helper, directly modeled on
  existing code.
- Debugging: trivial — `\c omnifile_tenant_<id>` and everything a user has
  is right there, unmixed with anyone else's.
- Drive ingestion later: unaffected — swapping the discovery source doesn't
  care which database it's writing to.
- Distributed services: none — still one PostgreSQL server, just one more
  database per user in it.

**Downside:** database-per-tenant doesn't scale indefinitely — into the
hundreds/thousands of tenants, per-database overhead (connection handling,
backup granularity) becomes a real operational concern. Not a concern at
pilot scale.

### Option B — Shared database and tables, `user_id` column + filtered queries

Add a `user_id` column to `metadata`/`chunks`/`vectors`/`jobs`, and add a
`WHERE user_id = %s` (or Postgres Row-Level Security policy) to every query
in `modules/metadata_storage/`, `modules/storage/`, `modules/buffer/`, and
the retrievers in `modules/retrieval/`.

- Isolation: correctness now depends on **every single query, everywhere,
  forever** including a filter correctly — the single most common root
  cause of real-world multi-tenant data leaks. RLS policies mitigate but
  don't eliminate this (still one missed `SET app.user_id` away from a
  leak).
- Reuse: **negative** — this directly makes the shared core user-aware,
  which the standing architecture rule explicitly rules out
  (`modules/` must stay platform/tenant-agnostic).
- Duplication: touches ~10+ files across every storage/retrieval module.
- Debugging: harder — a query returning "wrong" data requires checking
  whether the filter was applied correctly, not just which database you're
  connected to.

Rejected — actively works against priorities 1, 2, and 3 simultaneously.

### Option C — One Postgres *schema* per user, same database

Like Option A, but instead of separate databases, each user gets a
Postgres schema (`tenant_<user_id>`) inside one shared database, selected
via `search_path` embedded directly in the connection string (e.g.
`...?options=-c search_path=tenant_<id>`). Because the shared core's SQL
never qualifies table names with a schema prefix, this requires **zero**
changes to any query — identical reuse profile to Option A.

- Isolation: equally physical/namespace-based — same guarantee as A.
- Reuse: same as A — zero shared-core changes.
- Operational: one physical database to back up/manage instead of N — a
  real advantage at larger scale.
- Novelty: this specific pattern (schema selection via connection-string
  `options`) isn't used anywhere in this codebase yet, unlike Option A's
  database-per-dataset precedent — marginally more implementation risk for
  a first pass, though not architecturally different.

## Recommendation: Option A now, Option C as the documented next step

Start with **Option A (database-per-user)** for Milestone 2. It ties with
Option C on isolation and reuse (both are structural, both need zero
shared-core changes) but wins on priority 4 (simple implementation and
debugging) by reusing a pattern **already built, tested, and proven** in
this exact codebase — lowest possible implementation risk for the "shortest
path" this milestone asks for. Revisit Option C only if/when the number of
users makes N-databases operationally uncomfortable — the migration from A
to C later is small (both resolve to "a `metadata_database_url` string per
user"; only the provisioning helper changes), not a rewrite.

## Expected schema changes

- **No changes** to `metadata`/`chunks`/`vectors`/`jobs` DDL — each tenant
  database gets the exact same schema the desktop app already creates
  (every store's `_ensure_schema()` already runs idempotently on first
  use, same as it does today for `omnifile_test`).
- `CloudUserStore`'s `users` table: no new column needed. The tenant
  database name is derived deterministically from `user.id`
  (`omnifile_tenant_<user_id>`), mirroring `dataset_db_name()` — nothing
  new to keep in sync or risk going stale.

## Affected files (proposed, not yet built)

| File | Change |
|---|---|
| `omnifile/apps/api_cloud/tenant_db.py` | **New.** `tenant_db_name(user_id)`, `ensure_tenant_database(base_url, user_id) -> str` — directly modeled on `benchmark/service.py`'s `dataset_db_name`/`ensure_dataset_db`. |
| `omnifile/apps/api_cloud/dependencies.py` | Add `get_tenant_worker_config(user = Depends(get_current_user)) -> WorkerConfig`, resolving the per-user database via the new helper. |
| `omnifile/apps/api_cloud/routes/` | **New.** Minimal cloud index/search/ask routes, structurally mirroring `apps/api/routes/*.py`, each using the tenant-scoped config with the *unchanged* shared-core factories. |
| `tests/unit/test_cloud_tenant_isolation.py` | **New.** The acceptance test below. |
| `omnifile/modules/**` | **No changes.** |
| `omnifile/config/{worker,retrieval,generation}.py` | **No changes.** |
| `omnifile/apps/api/**`, `omnifile/apps/ui/**` | **No changes** (desktop). |

## Risks

- Database count grows 1:1 with users — fine at pilot scale, needs Option C
  (or a pooling strategy) revisited before scaling past roughly dozens–low
  hundreds of active tenants.
- First-login provisioning adds a one-time `CREATE DATABASE` latency
  (typically well under a second) — acceptable, no mitigation needed yet.
- Requires a Postgres role with `CREATEDB` for the cloud app's maintenance
  connection (same requirement `ensure_dataset_db` already has for the
  benchmark) — an ops/credentials detail, not an architecture risk.
- No new migration tooling is introduced or needed — schema creation stays
  the same idempotent `CREATE TABLE IF NOT EXISTS` pattern already in use.

## Milestone 2 acceptance flow (proposed test, not yet implemented)

1. User A signs in (existing Milestone 1 flow) → tenant database
   `omnifile_tenant_A` provisioned.
2. User B signs in → tenant database `omnifile_tenant_B` provisioned,
   fully separate from A's.
3. Each request resolves its own `WorkerConfig` via
   `get_tenant_worker_config` — no shared state between them.
4. Index different local test content into each tenant's database using
   the **unmodified** `build_text_indexing_engine(...).run_blocking(...)`.
5. Search/Ask each tenant using the **unmodified**
   `build_search_service`/`build_answer_service` — prove each only ever
   sees their own content.
6. Automated test asserts: User A's search results, chunks, and Ask
   citations never contain anything from User B's indexed content, and
   vice versa — cross-tenant access is structurally impossible (different
   database connections), not just empirically absent.

Drive ingestion is intentionally out of this acceptance flow — this
milestone proves the isolation mechanism using the existing local-folder
indexing path; swapping the discovery source to Drive is a later,
separate milestone once this foundation is in place.

## Smallest implementation sequence

1. `tenant_db.py` (naming + ensure-database helper) — unit-testable alone,
   touches nothing else.
2. `get_tenant_worker_config` dependency — wires #1 into the existing auth
   dependency chain.
3. One minimal cloud `POST /index` route using #2 + the unchanged
   `build_text_indexing_engine` — index a local test folder per tenant.
4. Cloud search/ask routes, same pattern, using #2 +
   `build_search_service`/`build_answer_service`.
5. The two-user isolation test (the acceptance flow above).
6. Update `HANDOFF.md`.
