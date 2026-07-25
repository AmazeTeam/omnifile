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
exchange mocked — no real network/credentials needed to run them). Both
skip without `CLOUD_DATABASE_URL` set, same convention as the existing
`METADATA_DATABASE_URL`-gated tests. The route tests additionally
`importorskip` on `authlib`/`httpx` so a desktop-only install's plain
`pytest` never breaks on missing the `cloud` extra.

**Deviations / known gaps:**
- Google Cloud Console app registration (OAuth consent screen, client
  ID/secret, authorized redirect URI) is a manual step outside this repo —
  not something to script or automate.
- Tests were verified for clean collection/skip behavior and for desktop
  import isolation; they were not run end-to-end against a live database in
  this environment (no reachable `CLOUD_DATABASE_URL`/Google credentials
  available). Run them against a real `omnifile_cloud` database before
  relying on this milestone in anger.
- `.gitignore`/CI were not touched — no CI job runs cloud tests yet since
  they need real infrastructure; add one when that's available.

## Next milestone

Per-user data isolation in the shared core (additive tenant scoping for
`metadata`/`chunks`/`vectors`/`jobs` — the current schema has no user
concept at all) — prerequisite for cloud indexing/search/ask to return only
a signed-in user's own documents.
