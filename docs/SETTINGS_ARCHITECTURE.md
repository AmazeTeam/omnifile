# Settings Architecture

One page, `apps/ui/src/features/settings/routes/SettingsPage.tsx`, spanning
both backends — the clearest example in the codebase of the desktop/cloud
integration policy in `DESKTOP_CLOUD_INTEGRATION.md`. This document explains
its structure and, importantly, *why* it looks the way it does — its
sections have two different origins that aren't obvious from reading the
file alone.

## Origin story (read this before changing the file)

This page's General/LLM/Advanced sections were **not** built as part of the
cloud work. They were ported from a sibling branch,
`feature/omnifile-v1-ui`, which built a full desktop Settings experience in
parallel with (not before, not after — *alongside*) the cloud milestones on
this branch. The Cloud/Connections section, in contrast, was built directly
on this branch as part of the cloud milestones.

Two sections have since been renamed for what they *are* rather than for how
they're implemented: **AI → LLM** (Image Analysis and Embedding are equally
"AI", so the old title named the category, not the card's subject) and
**Cloud / Connections → Connections (More data sources)** (the section's
value to a user is additional places to index from; "Cloud" described the
backend). The code, routes, and gating below are unchanged by the rename.

They were merged into one file deliberately — not left as two competing
implementations, not one overwriting the other. If you're wondering why the
file has both a Google-Drive-paste-a-link section and an Ollama-base-URL
input, that's why: it's one product's Settings page, assembled from two
lines of work that were solving different halves of the same problem.

## The sections

Laid out as a **two-column card grid** above the `xl` breakpoint, pairing
General/Omni balance, LLM/Image analysis, and Embedding/Connections, with
Advanced spanning the full width below them. The pairs are DOM order fed to
`grid-cols-2`, not placement classes, so a card that drops out (cloud mode,
backend down) reflows rather than leaving a hole. Below `xl` the container
caps at `max-w-lg` and falls back to the original single column.

```
General                    <- mode-agnostic, no backend needed
  Theme (light/dark/system)
  Interface scale
  Typography (sans / serif)

Omni balance                <- both modes (cloud: only once signed in)
  Remaining / consumed / total, as a progress bar
  Redeem a license key

LLM                         <- both modes (cloud: only once signed in)
  Provider (Groq / Ollama)
  Model, API key status / base URL
  Temperature
  Test connection

Image Analysis (VLM)        <- both modes (cloud: only once signed in)
  Provider, model, base URL, test connection

Embedding                   <- desktop only (!cloudModeEnabled)
  Provider, model; refuses to change unless the index is empty (409)

Connections (More data sources)   <- cloud mode only shows sign-in/Drive UI
  Cloud mode toggle          (always visible, in both modes)
  Account status              (cloud mode only)
  Drive folder connection     (cloud mode only)

Advanced                    <- both modes (cloud: only once signed in), collapsed by default
  Max answer tokens
  Context budget
  Default results (top_k)
  Search mode (dense / sparse / hybrid)   -- desktop only for now, see below
  Reranking (on/off)                       -- desktop only for now, see below
```

**Gating logic**, in the component:

```tsx
const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
const backendDown = !health.isLoading && !health.data?.reachable;
const { account } = useCloudAccount();
const settingsAvailable = !cloudModeEnabled || account !== null;

// General: always rendered.
// Connections: CloudModeToggle always rendered; AccountStatus and
//   DriveConnectionCard only when cloudModeEnabled.
// LLM / Image Analysis / Advanced: only when !backendDown &&
//   settingsAvailable (and, for Advanced, draft exists).
// Embedding: only when !backendDown && !cloudModeEnabled.
```

## Why LLM/Advanced ended up shared, not split into two components

`apps/api_cloud` gained its own `GET/POST /settings` +
`POST /settings/test-connection` (`apps/api_cloud/routes/settings.py`),
scoped to the signed-in tenant's own `TenantServices` instead of one
process-wide `app.state`. This document originally predicted that once
cloud got its own settings, AI/Advanced would need to become *two*
components (desktop's + a new cloud one) per
`DESKTOP_CLOUD_INTEGRATION.md`'s framework, reasoning that per-user cloud
config vs. process-wide desktop config was a mechanism difference large
enough to force a split.

That prediction turned out to be wrong, and it's worth recording why: the
mechanism difference (which config "current" resolves to) lives entirely
**server-side**, in which backend answers the request and how each route
resolves its own `Depends`. The wire shape the frontend sees —
`SettingsIn`/`SettingsOut`/`TestConnectionResult` — is byte-identical
either way, so one client (`real-settings.ts`, using
`backend-mode.ts`'s `getApiBaseUrl()` + `getFetchCredentials()`) and one
set of components work unmodified in both modes. The only genuinely new
frontend concept was gating on "is there a tenant to have settings for
yet" (`account !== null`) instead of "is this desktop mode" — see
`DESKTOP_CLOUD_INTEGRATION.md`'s own decision framework, case 1 ("is the
underlying data/logic the same → share the wire contract"), which this
turned out to match once cloud's route existed to compare against.

## Backend surfaces

**Desktop** (`apps/api/routes/settings.py`):
`GET /settings`, `POST /settings` (updates `GenerationConfig`/
`RetrievalConfig.default_top_k` live and **actually rebuilds the running
`AnswerService`** — not a value nobody reads; a lowered max-tokens visibly
truncates a real Ask answer, confirmed on the source branch), `POST
/settings/test-connection` (a real round-trip to the configured LLM).
`WorkerConfig.embedding_model_name` is deliberately **not** exposed —
changing it invalidates every existing vector, an operational decision, not
a settings toggle. "Current config" is one process-wide `app.state`. Also
updates `RetrievalConfig.search_mode`/`.use_reranker` — see
`docs/retrieval.md`'s "Settings: search mode and reranking" for how those
two reach Search and Ask (one live-mutated, one a `search_service` rebuild).

**Cloud** (`apps/api_cloud/routes/settings.py`): same three routes, same
wire shapes (imported from `apps/api_shared/wire.py`, not duplicated —
see `CLOUD_ARCHITECTURE.md`'s "Shared wire contracts"), same
actually-rebuilds-the-`AnswerService` behavior — but "current config" is
that request's authenticated tenant's own `TenantServices.generation_config`
/`retrieval_config`/`provider`, mutated in place. `GROQ_API_KEYS` stays one
shared, server-side, environment-level secret pool for every tenant (no
per-tenant API key storage) — `apiKeyPresent` reports whether that shared
key is configured, same as desktop. `searchMode`/`rerankingEnabled` are
**not yet threaded through this route body** — they exist on the shared
wire shape (so a cloud-mode Settings page renders the same controls) but
cloud's handler doesn't read or apply them yet; see this doc's "If you're
extending this page" below before wiring that up.

**Cloud, unrelated to AI config** (`apps/api_cloud/routes/drive.py`):
`GET /drive/status`, `POST /drive/folder` — see `CLOUD_ARCHITECTURE.md` for
the full Drive connection model. Not a settings CRUD in the same shape as
the AI section — folder selection is storage only, doesn't touch indexed
data (only `POST /index`, triggered from Library, does that).

## Omni balance

Same "both modes, one client" shape as AI/Advanced, one section earlier:
`GET /license/status` (`{omniLimit, omnisConsumed, omnisRemaining}`) and
`POST /license/activate` (`{key}` -> the same shape, after redeeming) exist
identically on `apps/api/routes/licensing.py` and
`apps/api_cloud/routes/licensing.py`, sharing `LicenseStatusOut` from
`apps/api_shared/wire.py` — so `real-license.ts` works unmodified in either
mode via `getApiBaseUrl()`/`getFetchCredentials()`, exactly like
`real-settings.ts`. "Balance" has no user-supplied scope: desktop answers
from its one local database, cloud from the signed-in tenant's own
database (see `docs/task - omni accounting.md` for the accounting model
itself — this page only displays and redeems, it never computes cost).

The balance can never be double-credited server-side
(`PostgresLicenseStore.redeem`), but redeeming an already-used key is a
409, not a silent success — the UI shows it as an error ("already
redeemed"), not a second "License redeemed" toast. See `docs/CHANGELOG.md`,
"Redeeming an already-used license key silently showed a second 'success'
toast".

Gated the same as AI (`!backendDown && settingsAvailable`): cloud has no
tenant database to answer from before sign-in, same reasoning as
"current config" below.

## Frontend files

| File | Role |
|---|---|
| `real-settings.ts` | Both modes: `getSettings`/`updateSettings`/`testConnection`, via `backend-mode.ts`'s `getApiBaseUrl()` + `getFetchCredentials()` (the latter needed for cloud's credentialed session cookie; a no-op for desktop's cookie-less `apps/api`) |
| `real-license.ts` | Both modes: `getLicenseStatus`/`activateLicense`, same `getApiBaseUrl()`/`getFetchCredentials()` pattern |
| `real-cloud-account.ts` | Cloud-only: `getCloudAccount`/`cloudLogout`/`cloudLoginUrl`/`getDriveConnection`/`connectDriveFolder` |
| `features/settings/hooks/use-cloud-account.ts` | TanStack Query wrapper, `enabled: cloudModeEnabled`; also read by `SettingsPage` itself to gate the AI/Advanced/Omni-balance sections |
| `features/settings/hooks/use-license-status.ts` | TanStack Query wrapper (`staleTime: 30_000`, no polling -- balance only changes from an action this page itself triggers), plus a `refresh()` invalidator called after a successful redeem |
| `features/settings/hooks/use-drive-connection.ts` | TanStack Query + mutation, `enabled: cloudModeEnabled && account !== null` |
| `features/settings/components/{AccountStatus,CloudModeToggle,DriveConnectionCard,OmniBalanceCard}.tsx` | Cloud UI (first three) / both-modes UI (`OmniBalanceCard`), each independently gated |

## If you're extending this page

- Adding a field to both modes: extend `SettingsIn`/`SettingsOut` in
  `apps/api_shared/wire.py` (both Python routes pick it up automatically)
  and the `Settings`/`SettingsUpdate` TS types in `real-settings.ts` by
  hand (no OpenAPI codegen yet, see that file's docstring) — the two
  routes' *bodies* (`apps/api/routes/settings.py` /
  `apps/api_cloud/routes/settings.py`) still need the field threaded
  through separately, since "current config" resolves from a different
  scope in each.
- Adding a cloud-only field: extend `DriveConnection`/`CloudUser` and their
  backend counterparts in `apps/api_cloud/routes/drive.py` /
  `auth.py`, following the same pattern.
- Adding something mode-agnostic (like theme): add it to the General
  section, unconditionally rendered, no backend call needed if possible.
- Do not add a third "track" — if a new setting needs both a desktop and a
  cloud implementation with genuinely different *shapes* (not just
  different config scopes, which the AI section proved isn't enough of a
  reason by itself), treat that as two features sharing a section heading,
  not one implementation trying to serve both.
