# ADR 0001 — Milestone 1: Cloud app skeleton + Google Sign-In

**Status:** Accepted, implemented, live-verified.
**Scope:** Authentication only. No Drive, no indexing/search/ask wiring, no
multi-tenant data isolation (that's ADR 0002).

## Objective

Stand up the cloud web app as a real, separate process with real Google
sign-in, without touching desktop or the shared indexing core at all.

## Decisions

### 1. Separate cloud app and database

`omnifile/apps/api_cloud/` is its own FastAPI process — different port
(`8001` by convention), different database (`CLOUD_DATABASE_URL`, never
`METADATA_DATABASE_URL`), different install extra (`pip install -e
".[cloud]"`). Desktop (`apps/api`, `apps/ui`) imports nothing from it; it
imports nothing desktop-only.

**Why:** the standing project rule is that desktop must keep working with
zero cloud dependencies — no cloud auth, no Google libraries, no cloud env
vars. A shared process or shared database would make that guarantee
unverifiable by inspection; a separate process/database makes it true by
construction (confirmed live: `import omnifile.apps.api.main` loads zero
`api_cloud` modules).

### 2. Google OAuth and session approach

- OAuth: Authlib, Authorization Code flow, `openid email profile` scope
  only (no Drive scope — deferred to whichever milestone adds Drive).
  Registered with **explicit endpoints** (`authorize_url`,
  `access_token_url`, `userinfo_endpoint`, `jwks_uri`) rather than
  `server_metadata_url` discovery, so building a login redirect — and every
  test that exercises it — never makes a live network call.
- Session: an opaque, server-issued random token (`secrets.token_urlsafe`),
  **never a JWT**. The cookie holds only the raw token; `CloudUserStore`
  keeps a SHA-256 hash of it plus which user and expiry — a leaked database
  dump can't be replayed as a live session. `HttpOnly`, `SameSite=Lax`,
  7-day TTL.

**Why:** an opaque server-side token can be revoked instantly (delete the
row); a JWT can't be un-issued before it expires. For a single-cookie,
single-service auth model with no cross-service token-passing need yet,
that revocability outweighs a JWT's statelessness benefit.

**Alternatives considered:** JWT session (rejected — no revocation without
an allow/denylist, which reintroduces server-side state anyway, at which
point the opaque-token approach is simpler); Google Identity Services'
client-side JS sign-in flow (rejected — pushes token handling into the
browser and still needs a server-side session afterward; the server-side
Authorization Code flow is the more standard, more auditable pattern for a
FastAPI backend with server-rendered/first-party session cookies).

### 3. Configuration loading order

`create_app()` calls `load_local_env()` **before** constructing the default
`CloudConfig()`. `CloudConfig`'s fields read `os.environ` at construction
time (dataclass `default_factory`); loading `.env` afterward (originally
done inside `lifespan`, which fires later at ASGI startup) left every field
reading an empty environment. This was a real, live bug — caught via direct
instrumentation of the outbound OAuth URL, not guessed — that silently sent
`client_id=None` to Google on every request. Fixed, and covered by a
regression test (`test_cloud_config_loading.py`) that fails again if the
ordering regresses.

### 4. Local cookie behavior

The session cookie's `Secure` flag is derived from the live request
(`secure=request.url.scheme == "https"`), not hardcoded or config-flagged.
Correct automatically in both plain-`http://localhost` dev and `https`
production, with no environment knob that could be left wrong in either
direction.

**Alternative considered:** a static `secure=True` (rejected — silently
breaks local dev, since browsers won't store/replay a `Secure` cookie over
plain http except via a `localhost`-specific exception some browsers grant
but not all); an explicit `COOKIE_SECURE` env flag (rejected — an extra
config surface for something already fully derivable from the request
itself; a flag can be forgotten or left wrong, `request.url.scheme` cannot).

## Impact on shared core

None. Nothing under `omnifile/modules/` or `omnifile/config/{worker,
retrieval, generation}.py` changed.

## Impact on desktop

None. `apps/api`/`apps/ui` unchanged; confirmed by import isolation check.

## Extensibility for future identity providers

Not built yet, deliberately (only Google is in scope). The shape that would
extend cleanly: `build_oauth_client` already takes `CloudConfig` and
constructs one named Authlib client (`"google"`); adding e.g. Microsoft or
GitHub would mean registering another named client the same way and adding
a second `/auth/<provider>/login` + `/auth/<provider>/callback` pair, both
converging on the same `CloudUserStore.upsert_user_by_google_sub`-shaped
call (renamed to something provider-neutral, e.g. `upsert_user_by_identity
(provider, subject, email, ...)`, with a `(provider, subject)` composite key
instead of `google_sub` alone). Not built now because there's no second
provider requirement yet — YAGNI — but the seam is narrow and known.

## Trade-offs and known limitations

- No CORS configured — no cloud frontend exists yet to need it.
- No sidecar/production process management, no updater, no code signing —
  all out of scope for an auth-only milestone.
- `CLOUD_OAUTH_STATE_SECRET` unset in current local testing (defaults to a
  placeholder) — fine for the transient login-flow CSRF cookie in dev, must
  be set to a real random value before any shared/production deployment.
- Database-per-tenant question (who owns which indexed data) is explicitly
  **not** addressed here — that's ADR 0002.
