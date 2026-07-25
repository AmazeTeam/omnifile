# apps/api_cloud — engineering handoff

The cloud web app: everything you need to set up, run, test, and continue
this part of the project without any prior context. See the root
`README.md` and `docs/*.md` for the desktop/shared-core baseline — this
file only covers the cloud layer. Update it at the end of every cloud
milestone, in place — one current doc, not a trail of dated snapshots.

---

## Architecture overview

`omnifile/apps/api_cloud/` is a **separate FastAPI process** from
`omnifile/apps/api` (the desktop-facing backend):

- Different port (`8001` by convention, vs. desktop's default `8000`).
- Different database (`CLOUD_DATABASE_URL`, never `METADATA_DATABASE_URL`).
- Different install extra (`pip install -e ".[cloud]"` — a base desktop
  install never pulls in Google/auth libraries).
- **Desktop imports nothing from this package; this package imports
  nothing desktop-only.** Verified by import isolation checks each
  milestone — this is a hard architectural rule, not a convention.

**Entry point:** `omnifile/apps/api_cloud/main.py`, run with
`uvicorn omnifile.apps.api_cloud.main:app --port 8001`. `create_app()` is
the composition root — it builds `CloudConfig`, the Google OAuth client,
and (in `lifespan`, at ASGI startup) `CloudUserStore` and
`TenantServiceRegistry`.

**Request flow today** (auth + tenant-scoped service resolution; no HTTP
routes call these services yet — see Milestone 2 below):

```
Browser --GET /auth/google/login--> Google consent screen
       <--GET /auth/google/callback (code)-- Google
       -- app upserts user, issues opaque session cookie -->
Browser --GET /me (cookie)--> get_current_user (session -> CloudUser)
                            --> get_tenant_services (CloudUser.id -> TenantServices)
                                  -> ensure_tenant_database() [tenant_db.py]
                                  -> build_text_indexing_engine / build_search_service /
                                     build_answer_service [UNCHANGED shared-core factories]
```

**Tenant model:** one PostgreSQL database per user
(`omnifile_tenant_<user_id>`), resolved **only** from the authenticated
session — never from a client-supplied id. See
[`adr/0002-milestone-2-tenant-isolation.md`](adr/0002-milestone-2-tenant-isolation.md)
for why this approach was chosen over shared-table row filtering or
schema-per-tenant.

**Key files:**

| File | Responsibility |
|---|---|
| `main.py` | Entry point / composition root |
| `auth.py` | Google OAuth routes: login, callback, `/me`, logout |
| `store.py` | `CloudUserStore` — `users`/`sessions` tables |
| `dependencies.py` | FastAPI DI: `get_current_user`, `get_tenant_services`, etc. |
| `tenant_db.py` | Per-user database naming + provisioning |
| `tenant_services.py` | `TenantServiceRegistry` — builds/caches per-tenant indexing/search/answer services |
| `../../config/cloud.py` | `CloudConfig` — all cloud env vars, one dataclass |
| `adr/` | Architecture Decision Records — the "why" behind each milestone |

Shared-core code this app calls **without modification**:
`build_text_indexing_engine`, `build_search_service`, `build_answer_service`
(all in `omnifile/modules/*/application/factory.py`) — same functions
desktop's `apps/api` calls. Nothing under `omnifile/modules/` or
`omnifile/config/{worker,retrieval,generation}.py` is cloud-aware in any way.

---

## Setup (from a clean clone)

### 1. Install

```bash
python -m venv .venv && . .venv/bin/activate       # Windows: .\.venv\Scripts\Activate.ps1
pip install -e ".[cloud,dev]"
```

### 2. PostgreSQL

```bash
createdb omnifile_cloud
```

The role in `CLOUD_DATABASE_URL` must have **`CREATEDB` privilege** — the
cloud app provisions one additional database per user automatically the
first time it resolves that user's tenant services (`omnifile_tenant_<id>`,
via `tenant_db.py`). A local superuser role (e.g. `postgres`) already has
this; a restricted role needs it granted explicitly
(`ALTER ROLE your_role CREATEDB;`).

### 3. Google Cloud Console (one-time, manual — not scriptable)

1. [console.cloud.google.com](https://console.cloud.google.com) → select
   or create a project.
2. **APIs & Services → OAuth consent screen** → choose **External** → fill
   in an app name and support email → under **Test users**, add every
   Google account that needs to sign in during development (the consent
   screen can stay in "Testing" mode — no Google review needed for that).
3. **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
   - Application type: **Web application**
   - Authorized redirect URI: `http://localhost:8001/auth/google/callback`
     (must match `GOOGLE_REDIRECT_URI` below **exactly**)
4. Copy the generated **Client ID** and **Client Secret** into `.env`.

### 4. `.env`

```bash
cp .env.example .env
```

Fill in (see [Environment variables](#environment-variables) below for the
full reference): `CLOUD_DATABASE_URL`, `GOOGLE_CLIENT_ID`,
`GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, `CLOUD_OAUTH_STATE_SECRET`.
`GROQ_API_KEY` (already used by desktop) is also needed if you want cloud
Ask to produce real LLM answers — see the note below.

`.env` must live at the **repository root** of whichever checkout/worktree
you're running from — it is not shared between separate git worktrees of
the same repo (each has its own working files).

### 5. Run

```bash
uvicorn omnifile.apps.api_cloud.main:app --reload --port 8001
```

### 6. Manually verify sign-in works

1. Open `http://localhost:8001/auth/google/login`.
2. Sign in with a Google account added as a test user → approve consent.
3. You should land on `http://localhost:8001/me` showing your profile as
   JSON.
4. `curl -X POST http://localhost:8001/auth/logout` then reload `/me` →
   should now 401.

### 7. Run the tests

```bash
# Fast, no database needed:
pytest tests/unit/test_cloud_config_loading.py -v

# Needs CLOUD_DATABASE_URL set (real PostgreSQL):
pytest tests/unit/test_cloud_store.py tests/unit/test_cloud_auth_routes.py -v
pytest tests/unit/test_cloud_tenant_isolation.py -v
```

Run the last two groups as **separate `pytest` invocations**, not combined
in one command — see [Known issues](#known-issues) below.

---

## Environment variables

Full reference; see `.env.example` for the authoritative, up-to-date list
with inline comments. **Names only below — put real values only in your
own gitignored `.env`.**

| Variable | Used by | Notes |
|---|---|---|
| `CLOUD_DATABASE_URL` | `CloudUserStore`, `tenant_db.py` | Separate PostgreSQL database from `METADATA_DATABASE_URL`. Role needs `CREATEDB`. |
| `GOOGLE_CLIENT_ID` | `auth.py` | From Google Cloud Console (step 3 above). Not confidential — appears in browser URLs by OAuth design. |
| `GOOGLE_CLIENT_SECRET` | `auth.py` | From Google Cloud Console. Confidential — never log or share. |
| `GOOGLE_REDIRECT_URI` | `auth.py` | Must exactly match the URI registered on the OAuth client in Console. |
| `CLOUD_OAUTH_STATE_SECRET` | `main.py` (`SessionMiddleware`) | Signs the *transient* OAuth login-flow CSRF cookie only — not the app's own session (that's an opaque, database-backed token, never a signed/JWT cookie). Any random string; rotate to invalidate logins currently in flight. |
| `GROQ_API_KEY` | shared `GenerationConfig` (desktop **and** cloud) | Cloud's Ask feature reuses the exact same key desktop/the demo UI use — there is no separate cloud-specific LLM key today. Only needed for real LLM answers; without it, `TenantServiceRegistry` still builds successfully but Ask calls will fail when they actually reach the LLM. |

---

## Milestone log

### Milestone 1 — Cloud app skeleton + Google Sign-In (done)

**What exists:** Routes `GET /auth/google/login`, `GET
/auth/google/callback`, `GET /me`, `POST /auth/logout`, `GET /health`.
Google OAuth scope `openid email profile` only — no Drive scope yet.
Session model: opaque, server-issued random token
(`secrets.token_urlsafe`), never a JWT. The cookie holds the raw token;
`sessions.token_hash` holds its SHA-256 hash, so a database leak can't be
replayed as a live session. Cookie: `HttpOnly`, `Secure` (derived from
`request.url.scheme`, so it's actually sent over local `http`), `SameSite=Lax`,
7-day TTL. `CloudUserStore` (`store.py`) holds `users`/`sessions` in
`CLOUD_DATABASE_URL` — not part of `modules/metadata_storage`, since auth
is a cloud-only concern.

**Not built (by design):** Drive scope/connector, indexing/search/ask HTTP
wiring, a cloud frontend (login redirects to `/me`, a JSON response, since
no UI exists yet), orgs/teams, CORS (no browser frontend to configure it for
yet).

**Live-verified:** login → consent → callback → `/me` → logout → `/me`-401
confirmed end-to-end against a real Google OAuth client and a real database.
Schema, `google_sub` UNIQUE constraint (no duplicate users on repeat
sign-in), and the raw `Set-Cookie` header's flags all confirmed by direct
inspection, not assumption.

**Three bugs found and fixed during live verification:**
1. `Missing "jwks_uri" in metadata` — the `openid` scope requires Authlib to
   validate the ID token against Google's JWKS. Fixed by adding
   `jwks_uri="https://www.googleapis.com/oauth2/v3/certs"` to the explicit
   OAuth registration (kept explicit endpoints rather than
   `server_metadata_url` discovery, to avoid a network call on every login
   and every test run).
2. Session cookie never sent back over local `http://localhost` — `Secure`
   was hardcoded `True`. Fixed: derived from the live request
   (`secure=request.url.scheme == "https"`) instead — correct automatically
   in both environments, no config knob to get wrong.
3. `invalid_client` (the actual root cause, found by instrumenting the
   outbound OAuth URL, not guessed): `create_app()`'s default
   `CloudConfig()` reads `os.environ` at construction time, but `.env` was
   only loaded inside `lifespan` (which fires later, at ASGI startup) — so
   the module-level `app = create_app()` always built its config against an
   empty environment, silently sending `client_id=None` to Google on every
   request. Fixed by moving `load_local_env()` to the top of `create_app()`.
   Regression test: `test_cloud_config_loading.py`.

**Deviations:** Google Cloud Console registration is inherently manual (not
scriptable — see Setup above). No CI job runs cloud tests yet (they need
real infrastructure).

### Milestone 2 — Tenant isolation foundation (done)

Full options analysis:
[`adr/0002-milestone-2-tenant-isolation.md`](adr/0002-milestone-2-tenant-isolation.md).
Chosen approach: **one PostgreSQL database per user**, modeled directly on
`modules/benchmark/service.py`'s existing per-BEIR-dataset database pattern.

**What exists:** `tenant_db.py` (naming + provisioning, described in
Architecture overview above), `tenant_services.py`'s
`TenantServiceRegistry` (builds one `TenantServices` — indexing engine,
search service, answer service — per user on first use, via the
**unchanged** shared-core factories, cached for the process lifetime so the
embedding model isn't reloaded on every request),
`dependencies.py`'s `get_tenant_services` (resolves tenant scope only from
`get_current_user`, i.e. only from the authenticated session).

**Zero changes** anywhere under `modules/` or
`config/{worker,retrieval,generation}.py`. Zero changes to desktop.

**No production HTTP routes added this milestone, on purpose** — there's no
Drive integration yet, so a public index/search/ask endpoint would only be
usable with a local-folder path, which is inappropriate to expose in
production. **Today, the only way to exercise `TenantServiceRegistry` is
directly in Python** (see `tests/unit/test_cloud_tenant_isolation.py`) —
there is no `curl`-able cloud index/search/ask endpoint yet. Routes arrive
with Drive ingestion in the next milestone.

**Live-verified** against real PostgreSQL, a real embedding model, and the
real indexing pipeline (no fakes for the core flow): two synthetic tenants,
each indexing their own locally-written test document with a unique marker
string, prove — separate tenant databases; search never returns the other
tenant's chunk text even when searching for their exact marker (with a
positive control confirming each tenant's own content is still findable);
and Ask's LLM context (inspected via a fake `LLMClient`, no network/API key
needed for this specific test) never contains the other tenant's marker —
Ask's isolation follows from Search's by construction, since
`AnswerService` is built with the same tenant-scoped `search_service`.

**Known cost, not a defect:** each tenant's first use loads the embedding
model **twice** (`build_search_service` and `build_text_indexing_engine`
each build their own by default, not sharing one). This already exists in
desktop's `apps/api/main.py` lifespan today — Milestone 2 reproduces the
same pattern per tenant rather than fixing a pre-existing inefficiency out
of scope for this milestone. Cost observed: roughly 1-2 minutes per tenant
on first use in this environment.

### Known issues

- **Running all four `tests/unit/test_cloud_*.py` files together in one
  `pytest` process crashes** with a native access-violation in `pyarrow`
  (pulled in transitively via `sentence-transformers` → `sklearn` →
  `pandas` → `pyarrow`) under Python 3.14 in this environment. Every file
  passes correctly run individually or in the two groupings under [Run the
  tests](#7-run-the-tests) above. This is a native-extension/Python 3.14
  compatibility issue, not an application defect — not something to "fix"
  in this project's code; re-check once upstream packages catch up with
  Python 3.14 support.
- No CI job exercises any cloud test yet (needs real PostgreSQL + Google
  credentials as secrets — infrastructure work, not code).

---

## Next milestone

Google Drive ingestion: swap the discovery source from local-folder
traversal to the Drive API, add the Drive OAuth scope (currently
deliberately excluded — see ADR 0001), and add the first real cloud HTTP
routes (index/search/ask) on top of Milestone 2's tenant-scoped service
wiring.
