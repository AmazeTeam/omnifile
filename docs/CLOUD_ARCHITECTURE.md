# Cloud Architecture

`omnifile/apps/api_cloud` is the cloud backend: Google sign-in, one Drive
folder per user, and the same indexing/search/ask pipeline desktop uses,
scoped per tenant. This document is the structural reference — **how** it's
built. For **why** each major decision was made, see the ADRs in
[`omnifile/apps/api_cloud/adr/`](../omnifile/apps/api_cloud/adr/). For the
milestone-by-milestone history (what shipped when, bugs found and fixed,
live-verification status), see
[`omnifile/apps/api_cloud/HANDOFF.md`](../omnifile/apps/api_cloud/HANDOFF.md)
— that file is the day-to-day source of truth for current state and setup
instructions; this file won't repeat its setup steps.

## Process boundary

A **separate FastAPI process** from desktop's `apps/api` — different port
(8001 vs 8000), different database (`CLOUD_DATABASE_URL`, never
`METADATA_DATABASE_URL`), different install extra (`pip install
-e ".[cloud]"` — a base desktop install never pulls in Google/auth
libraries). **Desktop imports nothing from this package; this package
imports nothing desktop-only.** This is verified by an import-isolation
check after every change (`import omnifile.apps.api.main` must load zero
`api_cloud` modules) — a hard invariant, not a convention that can quietly
erode.

Where desktop and cloud *do* share code, they share it through a **third,
neutral package** neither owns — see "Shared wire contracts" below and
`DESKTOP_CLOUD_INTEGRATION.md`.

## Entry point and request flow

`main.py`'s `create_app()` is the composition root. Auth (session +
tenant-service resolution):

```
Browser --GET /auth/google/login--> Google consent screen (openid email profile drive.readonly)
       <--GET /auth/google/callback (code)-- Google
       -- upserts user, saves Drive refresh token (encrypted), issues session cookie --
       -- redirects to config.frontend_url (the real UI, apps/ui) --
Browser --any authenticated request (cookie)--> get_current_user (session -> CloudUser)
                                              --> get_tenant_services (CloudUser.id -> TenantServices)
                                                    -> ensure_tenant_database() [tenant_db.py]
                                                    -> build_text_indexing_engine / build_search_service /
                                                       build_answer_service [UNCHANGED shared-core factories]
```

## Key files

| File | Responsibility |
|---|---|
| `main.py` | Entry point / composition root; CORS (credentialed, explicit origin allowlist) |
| `auth.py` | Google OAuth: login, callback, `/me`, logout |
| `store.py` | `CloudUserStore` — `users`/`sessions` tables |
| `drive_store.py` | `DriveStore` — encrypted Drive refresh token + one selected folder per user |
| `drive_client.py` | Drive API v3 REST wrapper (token refresh, folder metadata, file listing/download) |
| `drive_ingest.py` | Downloads a connected folder into a temp local dir for the *unmodified* indexing engine |
| `tenant_db.py` | Per-user database naming, provisioning, and `clear_tenant_index` |
| `tenant_services.py` | `TenantServiceRegistry` — builds/caches per-tenant indexing/search/answer services |
| `dependencies.py` | FastAPI DI: `get_current_user`, `get_tenant_services`, `get_drive_store`, etc. |
| `routes/{drive,index,search,ask}.py` | The actual HTTP surface |
| `web.py` | A minimal backend-only debugging page (`GET /`) — **not** the product frontend, see below |
| `../../config/cloud.py` | `CloudConfig` — every cloud env var, one dataclass |
| `../api_shared/wire.py` | Wire-contract types shared with desktop (not cloud-owned) |
| `adr/` | Architecture Decision Records |

## Tenant model

One PostgreSQL database per user (`omnifile_tenant_<user_id>`), resolved
**only** from the authenticated session — never from a client-supplied id.
Chosen over shared-table row filtering (rejected: makes the shared core
tenant-aware, and correctness depends on never forgetting a `WHERE` clause)
and schema-per-tenant (a viable future evolution, not needed at current
scale) — full comparison in
[`adr/0002-milestone-2-tenant-isolation.md`](../omnifile/apps/api_cloud/adr/0002-milestone-2-tenant-isolation.md).

`TenantServiceRegistry` builds one `TenantServices` (indexing engine,
search service, answer service, metadata_db) per user on first use, via the
**unchanged** shared-core factories (`build_text_indexing_engine`,
`build_search_service`, `build_answer_service` — same functions desktop's
`apps/api` calls), and caches it for the process lifetime. Rebuilding per
request would reload the embedding model every time (~1-2 minutes) —
that's a real, known cost on a tenant's *first* request in a process's
lifetime, not a bug.

## Session and Drive-token model

- **App session**: an opaque, server-issued random token
  (`secrets.token_urlsafe`), never a JWT. The cookie holds the raw token;
  `sessions.token_hash` holds its SHA-256 hash — a database leak can't be
  replayed as a live session. `HttpOnly`, `Secure` (derived from
  `request.url.scheme`, correct in both http-dev and https-prod), `SameSite=Lax`.
- **Drive refresh token**: encrypted at rest (Fernet,
  `CLOUD_TOKEN_ENCRYPTION_KEY`) in `drive_connections`, separate from the
  session table. `access_type=offline` + `prompt=consent` on every login
  guarantee Google reissues it every time (trade-off: the consent screen
  shows on every sign-in, not just the first).

## Drive ingestion model

"Download-then-index", not a native Drive discoverer: `drive_ingest.py`
downloads (or exports, for native Google Docs/Sheets/Slides) every
supported file in the connected folder into a temp local directory, then
hands that directory to the **completely unmodified**
`TenantServices.indexing_engine`. This is why `modules/` never changed for
Drive support — from the indexing engine's perspective, a Drive folder
downloaded to a temp dir is indistinguishable from any other local folder.
Not recursive (only direct children of the connected folder); folder
selection is paste-a-link/ID, not a folder-tree picker (`extract_folder_id`
+ `get_folder_metadata` in `drive_client.py`).

## Shared wire contracts

`omnifile/apps/api_shared/wire.py` holds the Pydantic models and helpers
that are byte-identical between desktop's `apps/api` and this app —
`SearchResultOut`, `AskRequest`, the SSE frame helper — because both sit on
top of the same shared-core dataclasses. Neither app imports the other;
both import this third package. Where the two apps' needs genuinely differ
(desktop's `IndexStatusOut` has per-file `failedFiles`; cloud's has
`filesDownloaded`), each app keeps its own model — see
`DESKTOP_CLOUD_INTEGRATION.md` for the full policy on when to share vs. when
to let two things stay different.

## What's deliberately not built (as of the latest milestone)

- No production HTTP route ever accepts a local filesystem path — the
  desktop-only local-folder indexing path stays test-only, exercised
  directly in Python (`tests/unit/test_cloud_tenant_isolation.py`), never
  exposed over HTTP on this app.
- No background job queue — indexing is a non-blocking start + poll
  `/index/status`, same pattern desktop already uses.
- No orgs/teams — one Google account maps to exactly one tenant.
- No CI job runs cloud tests yet (needs real PostgreSQL + Google
  credentials as secrets).

See `HANDOFF.md`'s "Next milestone" section for the current open items.
