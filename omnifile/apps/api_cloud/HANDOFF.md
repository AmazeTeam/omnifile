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
2. **APIs & Services → Library** → enable **Google Drive API**.
3. **APIs & Services → OAuth consent screen** → choose **External** → fill
   in an app name and support email → under **Data Access**, add the scope
   `.../auth/drive.readonly` → under **Test users**, add every Google
   account that needs to sign in during development (the consent screen can
   stay in "Testing" mode — no Google review needed for that).
4. **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
   - Application type: **Web application**
   - Authorized redirect URI: `http://localhost:8001/auth/google/callback`
     (must match `GOOGLE_REDIRECT_URI` below **exactly**)
5. Copy the generated **Client ID** and **Client Secret** into `.env`.

### 4. `.env`

```bash
cp .env.example .env
```

Fill in (see [Environment variables](#environment-variables) below for the
full reference): `CLOUD_DATABASE_URL`, `GOOGLE_CLIENT_ID`,
`GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, `CLOUD_OAUTH_STATE_SECRET`.
`GROQ_API_KEYS` (already used by desktop) is also needed if you want cloud
Ask to produce real LLM answers — see the note below.

`.env` must live at the **repository root** of whichever checkout/worktree
you're running from — it is not shared between separate git worktrees of
the same repo (each has its own working files).

### 5. Run

```bash
uvicorn omnifile.apps.api_cloud.main:app --reload --port 8001
```

### 6. Run the real UI against it (Milestone 4 — the primary way to use this)

```bash
cd omnifile/apps/ui
pnpm install
pnpm dev            # http://localhost:1420
```

Open `http://localhost:1420/#/settings` → **Switch to Cloud** → **Sign in
with Google** → approve consent → back in Settings, paste a Drive folder
link/ID → **Connect folder** → go to **Library** → **Index Drive folder** →
poll to completion → **Search**/**Ask** work exactly as they do in desktop
mode, now against your Drive content.

There is also a minimal standalone HTML page at `http://localhost:8001/`
(Milestone 3's `web.py`) that exercises the same backend without the React
app — useful for isolating a backend-only bug, not the primary way to use
this anymore. See the Milestone 4 note below on why its OAuth-callback
redirect target hasn't been changed.

### 7. Run the tests

```bash
# Fast, no database needed:
pytest tests/unit/test_cloud_config_loading.py -v
pytest tests/unit/test_drive_client.py tests/unit/test_drive_ingest.py -v

# Needs CLOUD_DATABASE_URL set (real PostgreSQL):
pytest tests/unit/test_cloud_store.py tests/unit/test_cloud_auth_routes.py -v
pytest tests/unit/test_drive_store.py tests/unit/test_drive_routes.py -v
pytest tests/unit/test_cloud_tenant_isolation.py -v
```

Run these as **separate `pytest` invocations**, not all combined in one
command — see [Known issues](#known-issues) below. UI-side:
`cd omnifile/apps/ui && pnpm build && pnpm lint && pnpm test`.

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
| `GROQ_API_KEYS` | shared `GenerationConfig` (desktop **and** cloud) | Cloud's Ask feature reuses the exact same key pool desktop/the demo UI use — there is no separate cloud-specific LLM key today. Only needed for real LLM answers; without it, `TenantServiceRegistry` still builds successfully but Ask calls will fail when they actually reach the LLM. |
| `CLOUD_TOKEN_ENCRYPTION_KEY` | `drive_store.py` (Fernet) | Encrypts each user's Drive refresh token at rest. Generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. |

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

**Not built in this milestone (by design; built in later ones — see below):**
Drive scope/connector (Milestone 3), indexing/search/ask HTTP wiring
(Milestone 3), a cloud frontend (Milestone 3's minimal page, then
Milestone 4's real React UI), CORS (Milestone 4). Orgs/teams remain out of
scope entirely (see ADR 0002 — per-user tenants, not per-organization).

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

### Milestone 3 — Drive ingestion, cloud routes, minimal web UI (done)

**What exists:** `drive_client.py` (Drive API v3 REST wrapper — token
refresh, folder metadata lookup, file listing, download/export),
`drive_ingest.py` (downloads a connected folder into a temp local dir, then
hands it to the **unchanged** `TenantServices.indexing_engine` — no Drive
awareness anywhere in the indexing pipeline itself), `drive_store.py`
(`DriveStore` — encrypted-at-rest refresh token + one selected folder per
user, `CLOUD_TOKEN_ENCRYPTION_KEY`/Fernet). Routes: `GET /drive/status`,
`POST /drive/folder` (paste a Drive folder URL or raw ID — validated and
resolved server-side via one Drive API call that proves both existence and
access), `POST /index` (rebuilds the tenant's index from the connected
folder — only on this call, never on folder selection), `GET
/index/status`, `GET /search`, `POST /ask` (both tenant-scoped, structurally
identical to desktop's `apps/api` routes). Drive scope added to the same
login consent as Milestone 1 (`openid email profile drive.readonly`) rather
than a separate incremental-auth step.

**Revised from the original plan mid-milestone:** folder selection was
originally going to be a "list my Drive folders" picker; changed to
paste-a-link/ID instead (simpler, no folder-tree UI needed) — `list_folders`
was removed from `drive_client.py` before ever shipping.

**`MismatchingStateError` update: resolved, or at least not reproducing.**
The `MismatchingStateError` reported mid-milestone did not recur once
retested live via the Milestone 4 UI (`--host localhost`, no `--reload`) —
sign-in, Drive folder connection, indexing, and Search all worked correctly
in a real end-to-end session. Not root-caused with certainty (could have
been the `127.0.0.1`/`localhost` consistency fix, could have been transient
during earlier port-conflict debugging) — the diagnostic logging stays in
`auth.py` (marked `TEMPORARY`) in case it resurfaces; remove once enough
sign-ins have passed cleanly to be confident it's gone for good.

**Live-verified**: real Google sign-in → real Drive folder connected
("Baraka") → indexed → **Search returns real results from that Drive
content**. This is the first fully-confirmed live pass of the actual
Milestone 3 flow.

**One real bug found in this live pass, fixed:** **Ask failed** with a
generic "Couldn't generate a response" message. Root-caused directly from
the server traceback (not guessed) — `openai.AuthenticationError: Invalid
API Key` from the Groq client, because `GROQ_API_KEY` was unset in this
worktree's `.env` (present in a different checkout's `.env`, same
worktree-vs-checkout mix-up as earlier milestones). Not a Search, retrieval,
or SSE-format bug: confirmed `/ask` uses the identical tenant `search_service`
`/search` does (same object, by construction in `tenant_services.py`), and
the SSE frame format the backend emits already matched what the frontend
expected. Two things fixed in `routes/ask.py`: (1) the `error` SSE frame now
carries the real exception message (`f"Couldn't generate a response: {exc}"`)
instead of a hardcoded generic string — safe to surface, LLM-client errors
here never echo back a credential; (2) added `logger.info` at each stage
(retrieval/prompt-assembly start, LLM stream start, response received with
delta count, done-event emitted) for future debugging, without touching
`modules/generation/` (off-limits — the stage boundaries observable from the
route are sufficient; exact retrieved-chunk count isn't visible without
modifying `AnswerService` itself).

### Milestone 4 — React UI becomes the primary OmniFile website (done)

The existing desktop UI (`omnifile/apps/ui`) — previously demoed only
against desktop's `apps/api` — is now the single frontend for **both**
backends. Discovery phase (what already existed, live-verified by running
the app) confirmed: 4 routes (Search/Ask/Library/Settings), Settings was a
bare placeholder with nothing to preserve, Search/Ask/Library were already
real against `apps/api`, and — important — no Benchmark or Logs pages exist
in this app at all (those live only in the separate Streamlit demo tool,
`e2e/`); adding them was explicitly out of this milestone's scope.

**What changed:**
- `lib/api/backend-mode.ts` — **new**, the one place that resolves which
  backend origin every `real-*.ts` file talks to (`http://127.0.0.1:8000`
  desktop / `http://localhost:8001` cloud), persisted via Zustand so the
  choice survives a reload. Replaced each `real-*.ts` file's own hardcoded
  `API_BASE_URL` fallback.
- `real-cloud-account.ts`, `real-cloud-index.ts` — **new**: `/me`,
  `/auth/logout`, `/drive/status`, `/drive/folder`, cloud `/index` +
  `/index/status`. Desktop has no equivalents; these are only ever called
  in cloud mode.
- **Settings → Cloud / Connections** (`features/settings/`): cloud-mode
  toggle, Google sign-in/out + current account, paste-a-link Drive folder
  connection with loading/error states — the placeholder had nothing to
  preserve, so this is new UI built in the existing feature-folder pattern
  (`components/`, `hooks/`), not a redesign of anything real.
- **Library, cloud mode** (`features/library/components/CloudIndexPanel.tsx`,
  `hooks/use-cloud-index.ts`): a completely different body when cloud mode
  is on — no multi-source list, no folder picker (cloud only ever has the
  one folder connected in Settings), one "Index Drive folder" action,
  live-polled status (running/completed/failed, done/failed/enqueued
  counts, elapsed time). Desktop mode's existing Source-list flow is
  **unchanged** — same component, same hook, same behavior as before this
  milestone.
- **Search and Ask pages: zero changes.** They only ever depended on
  `apiClient.search`/`apiClient.ask`, which now resolve through
  `backend-mode.ts` — the entire payoff of that boundary having existed
  already.
- **apps/api_cloud gets CORS** (`main.py`) — didn't exist before this
  milestone since no browser frontend needed it. `allow_credentials=True`
  (which desktop's `apps/api` CORS config doesn't set) plus every
  `real-*.ts` cloud call now passes `credentials: "include"` — both
  required for the session cookie to ride along on the UI's cross-origin
  requests to port 8001.

**Not changed:** `modules/`, desktop mode's behavior/UI, `apps/api`.

**Verified:** `pnpm build` (clean), `pnpm lint` (0 errors, the same 4
pre-existing warnings as before, none new), `pnpm test` (20/20, unchanged
from before this milestone — no regressions), and live in the running dev
server: mode toggle switches Settings/Library bodies correctly, cloud mode
with the backend down degrades cleanly (no console errors, "not signed in"
rather than a crash), cloud mode with the backend up shows real sign-in
links and correct empty/connected states.

**Known follow-up, not fixed now:** the OAuth callback (`auth.py`) still
redirects to `/` on port 8001 (Milestone 3's minimal page), not back to the
React UI on port 1420. Left alone deliberately — hardcoding a dev-server
port would break the packaged Tauri build, and the right fix (probably a
configurable post-login redirect, or the Tauri shell opening the system
browser for login and deep-linking back) wasn't in this milestone's
approved scope. Today: after signing in via the React UI's link, the
browser lands on the old minimal page; navigating back to
`http://localhost:1420/#/settings` shows the now-signed-in state correctly,
just requires that one manual step.

`pnpm format:check` reports issues in 105 files, effectively the whole
`src/` tree including files this milestone never touched (`vite.config.ts`,
`tsconfig.json`, etc.) — pre-existing drift, not introduced here (likely a
Prettier-version or CRLF/LF mismatch from the Windows checkout). Not
chased down as part of this milestone.

### Milestone 5 — Cross-branch Settings port: theme + AI provider (done)

**Investigation first.** A user reported missing theme/LLM-provider/Ollama
settings they remembered from "the UI." Checked git history across **all**
branches (`git log --all`), not just this one — `SettingsPage.tsx` on this
branch had exactly two versions ever (the original one-line placeholder, and
Milestone 4's Cloud/Connections addition). The richer settings existed, but
on a **sibling branch**, `feature/omnifile-v1-ui` (commits `7fa2881` "OmniFile
V1 UX implementation" and `cabaf5b` "Polish Settings for V1 and ship real
OmniFile branding"), diverged from the same ancestor
(`6fc4998`/`dd0c963`) this branch also starts from — parallel desktop-focused
work, not something removed from this branch's own history. That branch has
zero cloud work (`apps/api_cloud` doesn't exist there at all).

**Ported and merged, not replaced:** `apps/api/routes/settings.py`
(desktop-only — `GET/POST /settings`, `POST /settings/test-connection`;
actually rebuilds the running `AnswerService` in place, not just recording a
value nobody reads), `apps/api/main.py`'s wiring
(`GenerationConfig`/`RetrievalConfig` on `app.state`, `provider` tracked
explicitly, `settings_router` registered, CORS gains the `vite preview`
origin `:4173`), and the frontend's `real-settings.ts` (adapted to use
`backend-mode.ts`'s `getApiBaseUrl()` instead of the source branch's
hardcoded `API_BASE_URL`, consistent with Milestone 4's centralization).

`SettingsPage.tsx` now has four sections on one page: **General** (theme —
mode-agnostic, works offline), **Cloud / Connections** (Milestone 4,
unchanged), **AI** (provider/model/temperature/test-connection) and
**Advanced** (max tokens/context budget/default results) — the latter two
gated on **desktop mode only** (`!cloudModeEnabled`), since
`apps/api_cloud` has no `/settings` route; showing them in cloud mode would
just 404. Cloud mode's Settings page is unaffected by any of this.

**Not live-verified against a running desktop backend in this
environment** — `METADATA_DATABASE_URL` was never configured in this
worktree (pre-existing gap, not introduced here; same category as other
credentials this repo doesn't script around). What *was* verified live:
mode-switching correctly toggles which sections render, and desktop mode's
"Backend unavailable" state degrades gracefully (confirmed: General and
Cloud/Connections keep working, AI/Advanced correctly hide). The AI
section's actual save/rebuild/test-connection behavior matches the source
branch's code exactly and was reportedly live-verified there (a lowered
max-tokens visibly truncated a real Ask answer, per that branch's own code
comment) — re-verify here once a real `METADATA_DATABASE_URL` is set up.

**Icon/favicon work explicitly dropped mid-session** (user's call) — the
web favicon was already correct (a real OmniFile brand SVG, not a Vite
default, confirmed by inspection); the Tauri desktop icon set was still
Tauri's own scaffold placeholder and was regenerated from the real brand
mark (rendered correctly via a real browser engine — `resvg`/ImageMagick
both failed on the SVG's `color(display-p3 ...)` values and mask/filter
combo, rendering blank or a flat silhouette). Regenerated icon files are
left in place (a strict improvement over the placeholder) but **not
further verified** in a Tauri build — deprioritized, not broken.

### Milestone 6 — Consolidation: one product, not three tracks (done)

Standing policy going forward, written up in full in the new
[`docs/DESKTOP_CLOUD_INTEGRATION.md`](../../docs/DESKTOP_CLOUD_INTEGRATION.md):
treat desktop, cloud, and the UI as one product. Concretely this milestone:

- **Eliminated the two "temporary solution" items flagged in Milestone 4/5's
  follow-ups**: the OAuth callback now redirects to `config.frontend_url`
  (new `CloudConfig` field, `CLOUD_FRONTEND_URL`, defaults to the Vite dev
  server) landing on `/#/settings`, instead of the Milestone 3 minimal
  page's own `/`. The `TEMPORARY` diagnostic logging in `auth.py`
  (`MismatchingStateError` investigation) was removed — the flow has had
  multiple confirmed-clean live sign-ins since (Milestone 3's live pass and
  later), no recurrence.
- **Extracted duplicated API wire-contracts** into
  `omnifile/apps/api_shared/wire.py` — `SearchResultOut`, `AskRequest`, and
  the SSE frame helper were byte-identical, hand-duplicated between
  `apps/api/routes/{search,ask}.py` and `apps/api_cloud/routes/{search,ask}.py`.
  Both apps now import from this third, neutral package; neither imports
  the other (isolation invariant unchanged, verified). Where the two apps'
  needs genuinely differ (`IndexStatusOut`), nothing was forced together —
  see `docs/DESKTOP_CLOUD_INTEGRATION.md`'s decision framework.
- **Applied the Milestone 3 Ask error-message fix to desktop too** —
  `apps/api/routes/ask.py` previously still returned the generic
  "Couldn't generate a response. Try again." on failure; now surfaces the
  real exception message like cloud's route does. Same bug class, same
  fix, no reason for the two to diverge.
- **Did not** `git merge` the sibling branch (`feature/omnifile-v1-ui`)
  wholesale — deliberate, reviewed porting (as Milestone 5 did for
  Settings) remains the policy; a blind merge would import a large amount
  of unreviewed change against carefully-tested cloud work. Documented as
  the standing approach in `docs/DESKTOP_CLOUD_INTEGRATION.md`.
- **New architecture docs** under `docs/`: `UI_ARCHITECTURE.md`,
  `CLOUD_ARCHITECTURE.md`, `DESKTOP_CLOUD_INTEGRATION.md`,
  `SETTINGS_ARCHITECTURE.md`, `DEVELOPMENT_WORKFLOW.md` — meant to be
  sufficient for a new developer without this conversation's history;
  `HANDOFF.md` (this file) stays the milestone log and setup instructions,
  the ADRs stay the "why," the new docs are the structural reference.

**Verified:** all 42 fast/DB-backed cloud+Drive tests pass, the 3-test
tenant isolation suite passes (real embeddings, ~3 min), desktop and cloud
route registration both confirmed via `openapi()` schema inspection,
desktop import isolation reconfirmed (`api_shared` loads on desktop import,
`api_cloud` does not), frontend `pnpm build` unaffected (no frontend files
changed this milestone).

### Milestone 7 — Merge `origin/main`, verify docs against code (done)

`origin/main` had diverged substantially (85 files, ~5000 lines) since this
branch split off: VLM image indexing, a LangGraph-based organization agent,
connection pooling, a cross-encoder reranker, RAGAS eval, structure-aware
chunking, and housekeeping resume logic. Per direct instruction this turn,
merged it in wholesale (`git merge origin/main`) rather than selectively
porting — a deliberate reversal of Milestone 6's "did not merge the sibling
branch" policy, which was specifically about `feature/omnifile-v1-ui`, not
about ever integrating upstream `origin/main` history.

**Feature inventory — verified against code, not the docs' own claims:**

| Feature | Status | Evidence |
|---|---|---|
| VLM image indexing (caption/text/indexable JSON, one call per image) | **Implemented, tested** | `modules/image_analysis/` (`IVisionClient`, `OpenAICompatibleVisionClient`, `ImageWorker`, `KeyRotator` for `GROQ_API_KEYS` round-robin); wired into `build_text_indexing_engine` factory (`modules/text_indexing/application/factory.py`), so both `apps/api` and `apps/worker` get it for free — no `main.py` changes needed. Matches `docs/image_indexing.md`. |
| Image chunks searchable via composite `(job_id, image_index, chunk_index)` key, fan-in barrier for parent-job completion | **Implemented, tested** | Same factory; `JobStatus.ANALYZING_IMAGES`, `release_parent_if_ready()`, `reclaim_stuck_images` present and covered by `tests/integration/test_image_pipeline.py`. |
| Search/Ask over image-derived text | **Implemented** | Image chunks land in the same `chunks`/`vectors` tables as document text (`image_index=-1` marks doc text) — retrieval/answer layers need no image-awareness, they just see more chunks. |
| LangGraph organization agent (scan → profile → propose → plan → **human approval (interrupt)** → execute → summarize) | **Implemented, tested — but had 2 real installability bugs, now fixed** | `modules/agentic/application/organization_graph.py` builds a real `StateGraph`; propose-then-approve safety model, journaled/undoable moves via `IFileOps`; covered by `tests/unit/test_organization_agent.py` (passes without a DB) and `test_organization_agent_e2e.py` (DB-gated, errors in this worktree only because `.env`'s `METADATA_DATABASE_URL` is a placeholder, not a code defect). **`docs/agentic/organization_agent_plan.md` claims "Status: Plan only — nothing implemented" — that line is stale/wrong; do not trust it.** |
| File organization rules (propose folder scheme, safe moves) | **Implemented** | Read-only tools (`LLMClient`, `MetadataDB`, `HybridSearchService`) feed the plan; the only mutating capability is the new `IFileOps` port, confined to the target folder and always behind the approval gate. |

**Two real bugs found and fixed as part of this verification (not present in
any doc, found by trying to import the merged code):**
1. `organization_graph.py` used `langgraph.graph.StateGraph`/`END` with no
   `langgraph` dependency declared anywhere in `pyproject.toml` — the module
   was unimportable on a clean install. Fixed: added an `agentic` extra
   (`pip install -e ".[agentic]"`).
2. Same file had a stray top-level `from IPython.display import Image,
   display` — unused (not referenced anywhere in the file) and an
   undeclared dependency on top of that. Removed; not needed for anything.

**Merge conflicts (5 files, all content-level, none semantic surprises) —
resolved by keeping this branch's cloud/UI-consolidation architecture while
taking origin/main's real behavioral fixes:**
- `omnifile/apps/api/routes/search.py` — kept origin/main's fix (search's
  `top_k` now falls back to the live, Settings-editable
  `RetrievalConfig.default_top_k` instead of a hardcoded value disconnected
  from Settings), combined with this branch's `api_shared.wire.SearchResultOut`
  import (removes a duplicate local Pydantic model).
- `omnifile/apps/api/routes/settings.py` (add/add — both branches ported it
  from `feature/omnifile-v1-ui` independently) — kept this branch's docstring;
  origin/main's copy carried an unused `HTTPException` import and 3 unused
  `_GROQ_BASE_URL`/`_OLLAMA_DEFAULT_*` constants (dead code, dropped).
- `omnifile/apps/ui/src/lib/api/real-settings.ts` (add/add) — kept this
  branch's `getApiBaseUrl()` (backend-mode-aware) over origin/main's
  hardcoded `VITE_API_BASE_URL` fallback; strict superset.
- `omnifile/apps/ui/src/features/settings/routes/SettingsPage.tsx` — kept
  this branch's Cloud/Connections section and `!cloudModeEnabled` gating on
  AI/Advanced; origin/main had no cloud concept to reconcile against, so its
  side of every conflicting hunk was the pre-Cloud-gating version of the same
  code, not a real behavioral addition.
- `README.md` — kept both: origin/main's rewritten desktop quick-start plus
  this branch's cloud/architecture-docs pointers, and added the missing
  `docs/image_indexing.md` link.

**Verified locally (desktop + shared core + UI only, per instruction — cloud
not touched this milestone):**
- `pip install -e ".[dev,cloud,agentic]"` succeeds from a clean merge state.
- `python -c "import omnifile.apps.api.main; import omnifile.apps.api_cloud.main"`
  — both apps still import cleanly.
- Desktop/cloud import isolation reconfirmed via AST inspection (no real
  `import` of `apps.api_cloud` from `apps/api`, or `apps.api` from
  `apps/api_cloud` — one comment mentions `api_cloud` by name, not an import).
- `pytest tests` (`tests/unit/test_storage_worker_chunks.py` excluded — see
  below): **182 passed, 22 skipped, 10 failed, 31 errors.** Every failure/error
  traces to the same cause: this worktree's `.env` has
  `METADATA_DATABASE_URL=postgresql://USER:PASSWORD@...` (the literal
  placeholder from `.env.example`, never filled in here — the documented
  worktree-vs-main-checkout `.env` split), so DB-backed tests attempt a real
  connection and get `password authentication failed` instead of
  self-skipping. Zero failures are attributable to the merge itself.
- `pnpm tsc --noEmit` and `pnpm build` (apps/ui) both pass clean, no new
  errors from the merge.
- `e2e/` (Streamlit) received real changes (image-analysis demo view,
  organize view, eval panel) — all from `origin/main`'s own history via the
  merge, auto-applied with zero conflicts. No manual edits were made to
  `e2e/` this milestone, consistent with "keep Streamlit untouched" applying
  to this consolidation's own work, not to upstream history landing via merge.

**Known issue carried forward, not fixed this milestone:**
`tests/unit/test_storage_worker_chunks.py` does `from
tests.unit.test_retrieval import InMemoryChunkStore`, but `tests/` and
`tests/unit/` have had no `__init__.py` since a pre-fork ancestor commit
(`fcd5276`, both branches), so `tests.unit` isn't an importable package under
pytest's default rootdir insertion. Confirmed present on `origin/main` too —
not introduced by this merge, not in scope here.

### Milestone 8 — Full local verification against real PostgreSQL (done)

Milestone 7 merged `origin/main` but could only verify against a worktree
whose `METADATA_DATABASE_URL` was still the `.env.example` placeholder. This
milestone closed that gap: real database, real embeddings, real VLM, real
LLM, everything end to end. **Cloud was deliberately not touched.**

**The 45 "failures" from Milestone 7 were one configuration problem, not
code.** The `omnifile_test` database on this machine was not created by this
codebase. It carried a multi-tenant schema — `tenant_id NOT NULL` on
`chunks`, `chunks_buffer`, `jobs`, `metadata`, `metadata_buffer`,
`vector_buffer`, `vectors` — plus tables that exist nowhere in this repo
(`users`, `user_settings`, `connector_sources`, `connector_source_files`,
`google_connections`, `image_analysis_buffer`, and a `legacy_test_d481e42c`
leftover). It's the sibling/advanced cloud implementation's database, the
same one whose stray process fought us for port 8001 back in Milestone 1.
`tenant_id` appears in **zero** `.py` files here, so the desktop code's
`INSERT INTO vectors (vector_id, embedding)` could never satisfy it.

That database was **left untouched** (not ours, may be another branch's
working data). A clean `omnifile_desktop_test` was created instead:

| Test run | Result |
|---|---|
| Against the pre-existing `omnifile_test` | 21 failed, 24 errors, 192 passed |
| Against a clean `omnifile_desktop_test` | **237 passed, 0 failed, 0 errors** |

Note the clean run also has **zero skips** — previously ~22 tests skipped
themselves for want of a usable database, so this is the first run where the
DB-backed suite has actually executed on this branch.

**One real code defect found and fixed** (`modules/agentic/application/organization_graph.py`):
`build_graph()` called `app.get_graph().draw_mermaid_png()` on every
invocation. langgraph's `draw_mermaid_png()` defaults to
`MermaidDrawMethod.API`, which **POSTs the graph structure to the
third-party mermaid.ink service** — so every `OrganizationAgent()`
construction, including every test, made an outbound network call that
also disclosed the internal workflow shape externally, then wrote
`assets/workflow.png` and `print()`ed from library code. Removed (along
with a now-unused `import os`); the rendered diagram stays committed at
`assets/workflow.png`. This is why the agent now builds offline.

**End-to-end workflow verification** — a purpose-built script (not committed;
it was throwaway scaffolding) exercised the full stack against a dedicated
fresh database. The image test is the load-bearing one: the phrase
`ZEPHYR CALIBRATION CODE 7734` was rendered **only as pixels inside a PNG**
and existed in no document text anywhere, so finding it proves the real VLM
actually transcribed the image.

| Check | Result |
|---|---|
| Document indexing (`run_blocking`) | PASS — 3 files indexed |
| VLM image indexing writes image chunks | PASS — 1 image chunk, 2 text chunks |
| Search over document text | PASS — 3 hits |
| **Search finds image-only phrase** | **PASS — VLM transcription is searchable** |
| **Ask answers from image-derived text** | **PASS — answer contains `7734`** |
| **Ask citation attributed to the image** | **PASS — 1/1 citations `source_kind=image`** |
| Organization `plan()` moves nothing | PASS — 4 moves proposed, 2 folders, disk unchanged |
| Rejection moves nothing | PASS — approval gate holds |
| Approved execution moves files | PASS — 4 moved, 0 failed |
| Undo restores original layout | PASS — 4 restored, byte-for-byte original listing |

**Stale documentation corrected** (all verified against code first):
- `docs/agentic/organization_agent_plan.md` and
  `organization_agent_interfaces.md` both claimed *"Status: Plan only —
  nothing implemented."* Flatly false: every proposed contract, entity, and
  file exists, plus extras the docs never specified (`application/planner.py`,
  `tools/file_open_tool.py`, `tools/tool_registry.py`). Both status lines
  rewritten to "Implemented", with an explicit "where doc and code disagree,
  the code wins" note.
- `docs/retrieval_design.md` §2.3 "Not implemented" still listed the
  retrieval module, the API layer, BM25, the reranker, `modules/agentic/`,
  and image indexing as absent — all of which now exist. The file is an
  explicitly-historical draft pinned to commit `e3d5e2d` and its top banner
  says so, but someone searching straight into §2.3 would be misled, so an
  inline stale-warning was added rather than rewriting a historical record.
- `docs/image_indexing.md` was **checked and found accurate** — single VLM
  call returning `caption`/`text`/`indexable`, `ImageAnalysis.searchable_text()`
  joining the first two, `image_index == -1` for document text vs `>= 0` for
  image-derived, `source_kind` riding along for citations. No changes needed.

**Not a failure, worth knowing:** langgraph emits
`Deserializing unregistered type ... FileProfile/SchemeFolder/Move from
checkpoint` warnings when resuming a paused graph, and warns this will be
blocked in a future version. Harmless today (the checkpointer round-trips
our own dataclasses correctly), but it is a real forward-compatibility
notice — registering those types with langgraph's msgpack allow-list is
worth doing before a langgraph major upgrade. Similarly, a
`PythonFinalizationError` from `psycopg_pool`'s `__del__` at interpreter
shutdown is cosmetic teardown noise, not a leak.

### Milestone 9 — Two runtime bugs found by live Desktop UI testing (done)

Both surfaced only by driving the real UI against real Groq/PostgreSQL, not
by the test suite. Desktop-only; cloud untouched.

**1. Delete-during-indexing foreign-key race**
(`chunks_buffer_job_id_fkey`, "Key (job_id) is not present in table jobs").
`DELETE /index` deleted every job row under a path including ones still
mid-pipeline. Deleting the row doesn't stop the worker thread holding that
`job_id` -- an `ImageWorker` mid-VLM-call writes its chunks moments later
and violates the FK.

Fixed by making deletion lifecycle-aware, then extended into real
cancellation per follow-up UX feedback (blocking was the safe fix; being
*able to cancel* is the better product):
- `DELETE /index` refuses (409) by default when anything under the path is
  non-terminal, and accepts `?cancel=true` to stop the run first.
- Cancellation is a genuine drain, not a flag: `engine.stop()` →
  `WorkerOrchestrator.stop()` sets its stop event **and joins every worker
  thread**. A thread only re-checks that event *between* `run_once()` calls,
  so `join()` blocks until the in-flight call (e.g. a live VLM request)
  actually returns. By the time `stop()` returns nothing is claimed and
  nothing is writing, so the deletion below it -- which re-queries job state
  fresh -- is race-free. Stopping the whole engine is correctly scoped: this
  backend only ever runs one indexing pass at a time (Library's queue lives
  entirely on the frontend), so there is no other run to disturb.
- `RemoveResult` gained `cancelled: bool`. **The frontend cannot predict
  it**: a source's `health === "indexing"` is derived from
  `has_active_jobs()`, which is *global, not path-scoped*, so it can read
  "up-to-date" while this specific folder still has queued jobs. That was a
  real, observed bug -- the first version gated `cancel` on that stale
  health and users still hit the 409. The UI now always passes `cancel`
  (the removal dialog is already an explicit destructive confirmation) and
  reports what the backend says actually happened. Passing `cancel` for an
  idle folder is a no-op: the backend only stops something when that exact
  path really has in-flight work.
- `RemoveFolderDialog` shows "Indexing is still in progress → Cancel
  indexing and remove this folder?" when the source reads as indexing.

**2. VLM retry amplification / structured-output failures.** One flat
linear backoff was the wrong answer for both real failure modes, and the
job-level retry multiplied it (3 inline × up to 4 housekeeping = 12 calls
per image, which itself worsened the rate-limit pressure being reported).
`openai_vlm.py` now classifies each failure (`_classify`) and reacts:
- **`truncated`** (`json_validate_failed`, "max completion tokens reached
  before generating a valid document") -- not transient at all: the model
  ran out of room mid-JSON, so retrying at the same `max_tokens`
  reproduces the identical failure. The retry now *escalates* the budget
  (doubling, capped at 8192), and the default `max_tokens` went 1024 → 2048
  since a dense screenshot/table needs more than 1024 tokens of verbatim
  transcription.
- **`rate_limit`** -- honors the API's own `Retry-After` when present,
  otherwise exponential (not linear) backoff, capped at 60s.
- **Long rate limits fail fast instead of sleeping.** Found live: the Groq
  key hit its tokens-per-**day** limit and the API said "try again in
  33m17s". Honoring that header naively would have slept a worker thread
  for 33 minutes -- worse than the bug being fixed, since the image workers
  are a small fixed pool and one stalled thread blocks every image behind
  it. `_rate_limit_delay` returns `None` past `_MAX_INLINE_RETRY_WAIT_S`
  (60s), and the caller gives up immediately so the job-level housekeeping
  retry -- the layer actually designed for slow recovery -- handles it.

**Terminal-state audit (asked as part of this):** failed VLM work does
reach a terminal state, confirmed by reading the code rather than assuming.
`HousekeepingWorker._handle_failed` stops requeuing once
`retry_count >= policy.max_retries` (3 for `ERR_IMAGE_ANALYSIS_FAILED`) and
logs it as permanently failed. Embedded-image rows are marked terminally
FAILED immediately and are never housekeeping-requeued (re-running one
after its parent left the barrier would break the atomic-store guarantee);
`_recover_stuck_images` only touches still-non-terminal rows. Nothing is
reclaimed indefinitely.

**Verified live through the actual Desktop UI** (backend + Vite dev server
+ real Groq + real PostgreSQL), which is the only way either bug shows up:
- Reproduced the exact pre-fix conditions: 8 image jobs under one folder,
  2 in `analyzing_image` (workers genuinely mid-VLM-call), 6 queued.
- `DELETE` without `cancel` → 409, indexing continues, integrity intact.
- `DELETE` with `cancel=true` → `{"deletedCount":0,"cancelled":true}`, all
  8 jobs gone.
- Through the UI: clicked ✕ on an indexing source → dialog read "Indexing
  is still in progress / Cancel indexing and remove …" → confirmed →
  `DELETE …&cancel=true → 200`, row disappeared, Library returned to empty.
- **Zero `chunks_buffer_job_id_fkey` violations** and **zero orphaned
  `chunks_buffer` rows** across the whole session (was reproducible before).
- The new rate-limit classifier was observed working in the live log:
  `VLM call failed for notice_0.png (key ...IQEn, attempt 1/3, rate_limit)`.
- `tests/unit/test_image_analysis.py`: 26 passed (6 new tests covering
  classification, `Retry-After`, the exponential cap, the fail-fast path,
  and token escalation). Frontend `tsc --noEmit` clean.

**Follow-up, now fixed:** cancel-and-remove is synchronous and can take tens
of seconds (it blocks on the in-flight VLM call returning, up to
`request_timeout_s`). The dialog previously closed immediately, leaving the
row sitting there looking frozen. It now stays open in a pending state --
spinner + "Cancelling indexing…"/"Removing…", both buttons and the row's
own actions disabled, close-X and Esc/overlay dismissal suppressed -- and
only closes on success. `useLibrary.removeFolder` returns a boolean so a
failure keeps the dialog open and retryable instead of closing as if the
folder were gone.

**Unrelated observation:** `DELETE /index?path=…` matches via
`starts_with(file_path, …)`, so a path whose slash direction differs from
what discovery stored (`C:/…` vs `C:\…`) silently matches nothing and
returns `{"deletedCount":0}` with HTTP 200 instead of erroring. The UI
always passes the OS-native path so it isn't hit in practice, but it cost
real debugging time here and would bite any other API client.

**Second observation — `tests/integration/` is not isolated from
pre-existing database rows.** After the live UI session above, 4 integration
tests failed against the same database; each still passed *individually*,
and all 4 passed together again after truncating. The live backend had left
100 `jobs` + 100 `metadata_buffer` rows behind. Worth stating plainly
because the failure presents exactly like a code regression and isn't one —
the first hypothesis (a live server's worker threads racing the tests for
jobs) was also wrong, disproved by stopping the server and seeing the same
4 failures. Only clearing the leftover rows fixed it. Workaround and
truncate snippet documented in `docs/DEVELOPMENT_WORKFLOW.md`; the real fix
is per-test setup/teardown, not done here.

### Milestone 10 — Desktop/cloud feature-parity pass (done)

A verification pass (not a planned milestone — a direct request to check
whether cloud had kept up with recent desktop-side work) checked cloud
against desktop feature-by-feature: image indexing/search/Ask, Library,
Search, Ask, the indexing pipeline, progress reporting, and any other recent
desktop improvement. Two real bugs and three missing (not buggy) features
were found; all five addressed here. Desktop `apps/api`, `apps/ui`'s
non-cloud code paths, and `modules/` were **not** touched except where noted
(the two shared-wire refactors below).

**Bugs fixed:**

1. **Standalone images were never downloaded from Drive**, so they were
   never VLM-indexed — `drive_client.SUPPORTED_EXTENSIONS` predated VLM
   image indexing (Milestone 3 vs. the Milestone 7 merge) and was never
   revisited. Embedded images inside a downloaded PDF/PPTX were unaffected.
   Fixed by matching desktop's own discoverer whitelist.
2. **`/index` leaked a `tempfile.mkdtemp()` directory on every call**,
   forever. `TenantServices` gained `last_drive_temp_dir`; the previous
   run's directory is now removed before the next one starts (safe because
   `engine.stop()`, called immediately before, joins every worker thread
   first). Bounds the leak to at most one directory per tenant at a time —
   see "Known issues" for the small residual case this doesn't cover.

**Missing functionality closed:**

3. **No way to cancel an in-progress cloud indexing run** — newly relevant
   since bug #1's fix means Drive indexing can now actually hit slow,
   rate-limited VLM calls. `POST /index/cancel` added, same real-drain
   `engine.stop()` semantics desktop's `DELETE /index` already relies on.
4. **No cloud `/settings` route** (this file's own previous "Next milestone"
   item 1). `apps/api_cloud/routes/settings.py` (new): same
   `GET/POST /settings` + `POST /settings/test-connection` shape as
   desktop, scoped to the signed-in tenant's own `TenantServices`
   (`generation_config`/`retrieval_config`/`provider`, same Groq defaults
   desktop's `app.state` starts with) instead of one process-wide config.
   Actually rebuilds that tenant's `AnswerService` in place on save, same
   as desktop. `GROQ_API_KEYS` stays one shared, server-side secret pool for
   every tenant — no per-tenant key storage (see "Next milestone").
   `SETTINGS_ARCHITECTURE.md`'s prior prediction that this would need two
   separate AI-section components turned out to be wrong once the route
   existed to compare against: the wire shape is byte-identical, so one
   shared component works in both modes gated on "is there a tenant yet"
   instead of "which mode" — corrected in that doc, with the reasoning kept
   rather than silently deleted.
5. **No cloud Organization (AI clustering) view** — the newest desktop
   feature at the time of this pass, landed after every prior cloud
   milestone. `apps/api_cloud/routes/organize.py` (new): same read-only
   `plan()`-only contract as desktop's `/organize` (nothing here calls
   `execute()`/`undo()`; no files ever move), pointed at
   `TenantServices.last_drive_temp_dir` instead of a request-supplied path
   — cloud has exactly one Drive folder per tenant, so there's nothing for
   a client to choose. This only works because of bug #2's fix: the
   downloaded folder now reliably still exists (and still holds *this*
   tenant's actual files) between an index finishing and a later
   `/organize` call, instead of being an untracked, arbitrarily-timed OS
   temp directory. `LibraryPage`'s cloud body gained the same List/
   Organization tab structure desktop already has, reusing the identical
   `OrganizationTree` component and empty/analyzing/populated states
   (extracted into a shared `OrganizationView`) rather than a second
   implementation.

**Shared-wire refactors** (`apps/api_shared/wire.py`, following Milestone
6's precedent for search/ask): `SettingsIn`/`SettingsOut`/
`TestConnectionResult` and `OrganizeFileOut`/`OrganizeFolderOut`/
`OrganizeResponse` (with an `OrganizeResponse.from_scheme()` helper both
routes call) moved here from being hand-duplicated per app; desktop's
`apps/api/routes/settings.py` and `organize.py` refactored to import them
instead, with no behavior change.

**Verified:** `pytest tests/unit/test_drive_client.py tests/unit/test_drive_ingest.py`
(24 passed, including new `test_ingest_downloads_standalone_images`);
`pytest tests/unit/test_cloud_settings_routes.py` (4 passed — auth
required, fresh-tenant defaults, update persists, provider-switch resets
correctly); `pytest tests/unit/test_drive_routes.py`'s new
`test_index_cancel_is_a_safe_noop_when_nothing_is_running` and
`test_organize_400_when_nothing_indexed_yet` (both passed). `tsc -b --noEmit`
and `eslint .` clean on the frontend throughout, same 4 pre-existing
warnings, no new ones. Desktop import isolation reconfirmed after every
change (`import omnifile.apps.api.main` loads zero `api_cloud` modules).
**Not live-verified** against a real signed-in browser session, a real
Drive folder containing actual images, or a real Groq/Ollama round-trip in
this environment (no live Google OAuth flow or browser available here) —
see the manual test plan handed back with this pass.

### Known issues

- **Running all four `tests/unit/test_cloud_*.py` files together in one
  `pytest` process crashes** with a native access-violation in `pyarrow`
  (pulled in transitively via `sentence-transformers` → `sklearn` →
  `pandas` → `pyarrow`) under Python 3.14 in this environment. Every file
  passes correctly run individually or in the two groupings under [Run the
  tests](#7-run-the-tests) above. This is a native-extension/Python 3.14
  compatibility issue, not an application defect — not something to "fix"
  in this project's code; re-check once upstream packages catch up with
  Python 3.14 support. The same crash reproduces *within* one file if two
  real tenants (two embedding-model loads) happen in one process — keep new
  cloud route tests to one real tenant, or a single-tenant series of
  requests, per test.
- No CI job exercises any cloud test yet (needs real PostgreSQL + Google
  credentials as secrets — infrastructure work, not code).
- **`TenantServices.last_drive_temp_dir` still leaks the very last download
  directory before a process shuts down** (Milestone 10 bounded this to "at
  most one directory per tenant at a time" by cleaning up the *previous*
  run's directory on the next `/index` call — see that milestone — but the
  final one has nothing after it to trigger cleanup). A much smaller residual
  issue than the previous unbounded-per-call leak; fixing it fully needs a
  shutdown hook, out of scope for that pass.

---

## Next milestone

Not yet planned/approved. Remaining open items:

1. Remove the temporary per-stage `logger.info` calls in
   `apps/api_cloud/routes/ask.py` once Ask's live behavior has settled
   (they're diagnostic, not load-bearing — safe to trim once nobody's
   actively debugging Ask issues).
2. Decide whether to formally reconcile with `feature/omnifile-v1-ui`
   (either by continuing to selectively port from it, per
   `docs/DESKTOP_CLOUD_INTEGRATION.md`'s policy, or retiring it once
   nothing worth porting remains) rather than leaving it open-ended.
3. Clean up the last per-tenant Drive temp directory on process shutdown
   (see "Known issues" above) — needs an ASGI shutdown hook iterating
   `TenantServiceRegistry`'s cached tenants, not built yet.
4. A per-tenant API key for cloud's AI section (Milestone 10 kept
   `GROQ_API_KEYS` as one shared, server-side secret pool for every tenant,
   matching the pre-existing scope note in `CLOUD_ARCHITECTURE.md` — letting
   each user supply their own key is a real, separate feature, not
   attempted here).
