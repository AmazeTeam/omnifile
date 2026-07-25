# apps/api_cloud — engineering handoff

Cloud milestone tracking. Update this file at the end of every cloud
milestone, in place — one current doc, not a trail of dated snapshots. See
the root `README.md` and `docs/*.md` for the desktop/shared-core baseline;
this file only covers the cloud layer.

## Milestone 1 — Cloud app skeleton + Google Sign-In (done)

**What exists now:**
- `omnifile/apps/api_cloud/` — a separate FastAPI process from
  `omnifile/apps/api`. Different port (`8001` by convention), different
  database (`CLOUD_DATABASE_URL`), different install extra (`pip install
  -e ".[cloud]"`). Desktop imports nothing from this package; this package
  imports nothing desktop-only.
- Routes: `GET /auth/google/login` (redirect to Google), `GET
  /auth/google/callback` (exchanges the code, upserts the user, issues a
  session), `GET /me` (current user or 401), `POST /auth/logout`, `GET
  /health`.
- Google OAuth scope requested: `openid email profile` only — no Drive
  scope yet (Milestone 3).
- Session model: opaque, server-issued random token (`secrets.token_urlsafe`),
  never a JWT and never client-decodable. The cookie holds the raw token;
  `sessions.token_hash` holds its SHA-256 hash, so a DB leak doesn't hand out
  live sessions. Cookie is `HttpOnly`, `Secure`, `SameSite=Lax`, 7-day TTL.
- Storage: `omnifile/apps/api_cloud/store.py`'s `CloudUserStore` — `users` +
  `sessions` tables in their own PostgreSQL database (`CLOUD_DATABASE_URL`).
  Not part of `modules/metadata_storage` on purpose — auth is a cloud-only
  concern, not shared-core.
- Config: `omnifile/config/cloud.py`'s `CloudConfig`, following the same
  dataclass-from-env pattern as `WorkerConfig`/`GenerationConfig`.

**Not built yet (by design, later milestones):** Google Drive scope/connector,
any indexing/search/ask wiring, multi-user data isolation in the shared
indexing tables, a cloud frontend (login redirects to `/me` today — a JSON
response — because no UI exists yet), orgs/teams, CORS (no browser frontend
to configure it for yet).

**How to run locally:**
```bash
pip install -e ".[cloud,dev]"
createdb omnifile_cloud
# .env: set CLOUD_DATABASE_URL, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET,
# GOOGLE_REDIRECT_URI, CLOUD_OAUTH_STATE_SECRET (see .env.example)
uvicorn omnifile.apps.api_cloud.main:app --reload --port 8001
```
Manual verification: open `http://localhost:8001/auth/google/login` in a
browser, complete Google's consent screen, land on `/me` showing your
Google profile as JSON. `POST /auth/logout` (e.g. via `curl -X POST`) then
`GET /me` should 401.

**Tests:** `tests/unit/test_cloud_store.py` (DB adapter),
`tests/unit/test_cloud_auth_routes.py` (route smoke tests, Google OAuth
exchange mocked), `tests/unit/test_cloud_config_loading.py` (regression test,
see below). All skip without `CLOUD_DATABASE_URL` set (config-loading test
excepted — it needs no DB), same convention as the existing
`METADATA_DATABASE_URL`-gated tests. The route/DB tests additionally
`importorskip` on `authlib`/`httpx` so a desktop-only install's plain
`pytest` never breaks on missing the `cloud` extra.

**Live-verified** (real `omnifile_cloud` database, real Google OAuth client,
real browser consent flow): login → consent → callback → `/me` → logout →
`/me`-401 all confirmed working end-to-end. `users`/`sessions` schema
confirmed correct via direct inspection; `google_sub` UNIQUE constraint
confirmed preventing duplicate users on repeat sign-in. Session cookie's raw
`Set-Cookie` header confirmed carrying `HttpOnly; Secure; SameSite=lax;
Max-Age=604800`.

**Three bugs found and fixed during live verification** (all covered by the
existing or a new automated test):
1. **`Missing "jwks_uri" in metadata`** — the `openid` scope requires
   Authlib to validate the ID token's signature against Google's JWKS.
   Fixed by adding `jwks_uri="https://www.googleapis.com/oauth2/v3/certs"`
   to the explicit OAuth registration (kept explicit endpoints rather than
   switching to `server_metadata_url` discovery, to avoid adding a network
   call to every login and to every test run).
2. **Session cookie never sent back over local `http://localhost`** — the
   `Secure` flag was hardcoded `True`. Fixed: derived from the live request
   instead (`secure=request.url.scheme == "https"`) — correct automatically
   in both plain-http local dev and https production, no new config knob.
3. **`invalid_client` — the actual root cause**: `create_app()`'s default
   `CloudConfig()` reads `os.environ` at construction time, but `.env` was
   only loaded inside `lifespan` (which fires later, at ASGI startup) — so
   the module-level `app = create_app()` always built its config against an
   empty environment, silently sending `client_id=None` to Google on every
   request. Fixed by moving `load_local_env()` to the top of `create_app()`,
   before `CloudConfig()` is constructed. Caught via direct instrumentation
   of the outbound authorization URL, not guessing.
   Regression test: `test_cloud_config_loading.py`.

**Deviations / known gaps:**
- Google Cloud Console app registration (OAuth consent screen, client
  ID/secret, authorized redirect URI) is a manual step outside this repo —
  not something to script or automate.
- `.gitignore`/CI were not touched — no CI job runs cloud tests yet since
  they need real infrastructure; add one when that's available.

## Milestone 2 — Tenant isolation foundation (done)

See `adr/0002-milestone-2-tenant-isolation.md` for the full options
analysis. Summary: **one PostgreSQL database per user** (ADR 0002, Option
A), directly modeled on `modules/benchmark/service.py`'s per-dataset
database pattern.

**What exists now:**
- `omnifile/apps/api_cloud/tenant_db.py` — `tenant_db_name(user_id)` +
  `ensure_tenant_database(base_url, user_id)`. Deterministic naming, no
  stored mapping to keep in sync. Creates the tenant's database on the same
  PostgreSQL server as `CLOUD_DATABASE_URL` if it doesn't exist yet.
- `omnifile/apps/api_cloud/tenant_services.py` — `TenantServiceRegistry`.
  Builds one `TenantServices` (indexing engine, search service, answer
  service) per user on first use via the **unchanged**
  `build_text_indexing_engine`/`build_search_service`/`build_answer_service`
  factories, and caches it for the process lifetime (rebuilding per request
  would reload the embedding model every time).
- `dependencies.py`'s new `get_tenant_services` — resolves tenant scope
  **only** from `get_current_user` (the authenticated session). No route,
  test, or client can pass a tenant id directly.
- **Zero changes** anywhere under `modules/` or `config/{worker,retrieval,
  generation}.py`. Zero changes to desktop.
- **No production HTTP routes added this milestone on purpose** — there's
  no Drive integration yet, so a public index/search/ask endpoint would
  only be usable with an (inappropriate for production) local-folder path.
  The foundation is exercised directly in tests; routes come with Drive
  ingestion in the next milestone.

**Live-verified** (real PostgreSQL, real embedding model, real indexing
pipeline — not fakes): two synthetic tenants, each indexing their own
locally-written test document with a unique marker string, prove:
- Separate tenant databases (`test_two_tenants_get_separate_databases`).
- Search never returns the other tenant's chunk text, even when searching
  for their exact unique marker (`test_search_results_never_cross_tenants`)
  — while each tenant's own content is still findable (positive control).
- Ask's LLM context (inspected via a fake `LLMClient`, no network/API key
  needed) never contains the other tenant's marker
  (`test_ask_context_never_crosses_tenants`) — since `AnswerService` is
  built with the same tenant-scoped `search_service`, Ask's isolation
  follows from Search's by construction.

**Known cost, not a defect:** each tenant's first use loads the embedding
model **twice** (once via `build_search_service`, once via
`build_text_indexing_engine` — they don't share an injected embedder by
default). This already exists in desktop's `apps/api/main.py` lifespan
today; Milestone 2 reproduces the same pattern per tenant rather than fixing
a pre-existing inefficiency out of scope for this milestone. Cost: ~1-2
minutes per tenant on first use in this environment.

**Known environment issue, not a code defect:** running all four
`tests/unit/test_cloud_*.py` files together in one `pytest` process trips a
native access-violation crash in `pyarrow` (pulled in transitively via
`sentence-transformers` → `sklearn` → `pandas` → `pyarrow`) under Python
3.14 in this environment. Every file passes correctly when run
individually or in the groupings used during verification. Not something
this milestone's code caused or should fix (native package compatibility,
not application logic) — run cloud tests split across a couple of `pytest`
invocations until upstream Python 3.14 support for these packages matures.

## Next milestone

Google Drive ingestion: swap the discovery source from local-folder
traversal to the Drive API, add the Drive OAuth scope (currently
deliberately excluded, see ADR 0001), and add the first real cloud HTTP
routes (index/search/ask) on top of this milestone's tenant-scoped service
wiring.
