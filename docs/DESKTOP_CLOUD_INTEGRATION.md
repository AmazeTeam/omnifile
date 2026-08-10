# Desktop / Cloud Integration

OmniFile is **one product** with two backends and one frontend, not three
separate tracks that happen to share a name. This document is the
authoritative statement of that policy, what's actually shared today, the
isolation invariants that stay non-negotiable, and how to make a decision
about sharing vs. duplicating code the next time it comes up.

## The standing rule

> Treat OmniFile as one product with one architecture. Consolidate features
> instead of rebuilding them elsewhere. Keep a single source of truth for
> shared UI, API contracts, and architecture.

Concretely, this means: before adding a new capability to desktop *or*
cloud, check whether the other one needs the same thing eventually. If a
piece of logic is genuinely identical between them, it belongs in a shared
location (see below), not copy-pasted. If it's genuinely different, don't
force artificial parity — two honestly-different things pretending to be
one abstraction is worse than two clearly-separate things.

## What's shared today

| What | Where | Why it's safe to share |
|---|---|---|
| Indexing, extraction, chunking, embedding, storage, retrieval, generation | `omnifile/modules/` | Platform-agnostic by construction — never touched for either desktop or cloud work. See "The one absolute rule" below. |
| The frontend | `omnifile/apps/ui` | One React app, one codebase, mode-switched at runtime (`lib/api/backend-mode.ts`) — not two UIs. See `UI_ARCHITECTURE.md`. |
| `/search`, `/ask`, `/settings`, `/organize` wire contracts | `omnifile/apps/api_shared/wire.py` | `SearchResultOut`, `AskRequest`, the SSE frame helper, `SettingsIn`/`SettingsOut`/`TestConnectionResult`, `OrganizeFileOut`/`OrganizeFolderOut`/`OrganizeResponse` are byte-identical between `apps/api` and `apps/api_cloud` because both sit on the same shared-core dataclasses (or, for Settings, resolve to the same `GenerationConfig`/`RetrievalConfig` shape). Neither app imports the other; both import this third package. |
| Settings' theme section | `apps/ui/src/features/settings/routes/SettingsPage.tsx` | Client-only, no backend involved — genuinely mode-agnostic. |
| Settings' AI/provider section (frontend) | `apps/ui/src/features/settings/routes/SettingsPage.tsx` + `real-settings.ts` | Once both backends exposed the identical wire shape (see row above), the *client* code had nothing mode-specific left — one component, gated on "is there a tenant yet" (`account !== null` in cloud mode) rather than "which mode." See `SETTINGS_ARCHITECTURE.md`'s "Why AI/Advanced ended up shared, not split" for the full reasoning, including why an earlier version of this document predicted the opposite. |
| Library's Organization view (frontend) | `apps/ui/src/features/library/routes/LibraryPage.tsx`'s `OrganizationView` + `components/OrganizationTree.tsx` | Same reasoning as Settings above: once cloud's `/organize` returned the identical shape, the empty/analyzing/populated states had nothing left to duplicate — only *what triggers* analysis differs (per-source calls vs. one tenant-scoped call), which stays in each mode's own hook. |

## What's deliberately *not* shared, and why

| What | Desktop | Cloud | Why not forced together |
|---|---|---|---|
| Indexing trigger | `POST /index {path}` — any local folder | `POST /index` — no path, always the one connected Drive folder | Different inputs, different security posture (a public cloud endpoint must never accept an arbitrary filesystem path) |
| `IndexStatusOut` | has per-file `failedFiles` | has `filesDownloaded` | Different domains — local per-file failure tracking vs. a Drive download count. Forcing one shape would mean fake fields on one side. |
| Library UI | multi-source list, add/sync/remove | one connected folder, one index action | Cloud's Drive model genuinely only supports one folder per user today (see ADR 0002) — the UIs reflect that honestly instead of pretending cloud has "sources" |
| `/organize`'s target-folder resolution | explicit `path` in the request body (a user can have multiple Library sources) | resolved server-side from `TenantServices.last_drive_temp_dir` (cloud only ever has the one folder) | Same "indexing trigger" reasoning — the *route* stays separate even though the *response shape* is shared (see table above); a public cloud endpoint accepting an arbitrary path is the same security posture problem as indexing. |
| Settings' AI/provider section, config storage | one process-wide `app.state.generation_config` | one `TenantServices.generation_config` per signed-in tenant | The wire shape and frontend are shared (see table above) — only *where* "current config" lives differs, entirely server-side and invisible to the client. A per-tenant API key (letting each cloud user supply their own) remains unbuilt; `GROQ_API_KEYS` is still one shared, server-side secret pool for every tenant. |
| Auth/session | none | Google OAuth, opaque session cookies | Desktop has no concept of "signed in"; forcing one would be pure overhead for desktop users |

## The one absolute rule: `modules/` stays platform-agnostic

`omnifile/modules/` (indexing, retrieval, generation, storage, etc.) must
**never** become aware of tenants, auth, cloud providers, or desktop-vs-
cloud at all. Every milestone of the cloud build-out has held this line —
tenant isolation is achieved by pointing an unchanged `WorkerConfig` at a
different database per user (see `CLOUD_ARCHITECTURE.md`'s tenant model),
not by adding a `tenant_id` column or `if cloud_mode` branch anywhere in
`modules/`. If a change to `modules/` seems necessary to support a cloud or
desktop-specific feature, that's a signal to find a different seam (a new
adapter, a config value, a wrapping layer in `apps/`), not to make the core
aware of the platform calling it.

## Isolation invariants (verified after every change)

1. `import omnifile.apps.api.main` (desktop) must load **zero**
   `omnifile.apps.api_cloud.*` modules.
2. `omnifile.apps.api_cloud` must never import from `omnifile.apps.api`
   (desktop) directly. Shared wire contracts go through
   `omnifile.apps.api_shared` instead.
3. A base `pip install -e .` (no `cloud` extra) must be able to run desktop
   and its tests without installing any Google/auth library.
4. Nothing under `omnifile/modules/` or `omnifile/config/{worker,retrieval,
   generation}.py` reads a cloud-only environment variable or imports from
   `apps/api_cloud`.

## How to decide: share, or keep separate?

Ask, in order:

1. **Is the underlying data/logic the same?** (e.g. both routes return a
   `SearchResult` built from the same shared-core dataclass) → share the
   wire contract via `api_shared`, not the whole route (the route's
   *dependency resolution* — global singleton vs. tenant-scoped — stays
   separate; only the shape that's genuinely identical moves).
2. **Is the underlying concept the same but the constraints differ?** (e.g.
   indexing exists in both, but cloud can't accept an arbitrary path) →
   keep separate routes/handlers, share only what's truly common
   (`build_text_indexing_engine` itself, called by both).
3. **Does one side have a concept the other fundamentally doesn't?** (e.g.
   Drive connection, Library's "Source" list) → don't force it into a
   shared abstraction. Build it where it belongs, gate its UI on the
   relevant mode (see `UI_ARCHITECTURE.md`'s mode-dependent rendering).

## On the sibling branch (`feature/omnifile-v1-ui`)

A parallel branch exists with its own desktop-focused UI work (Settings'
theme/AI sections, some branding) that diverged from the same ancestor as
the cloud work. Rather than a blind `git merge` (large, unreviewed,
high-risk against carefully-tested cloud work), the policy going forward is
**deliberate, reviewed porting**: when a genuine gap is found (as Settings
was), read the sibling branch's implementation, port only what's needed,
merge it with what already exists rather than overwriting, verify both
modes, and document it. Do not merge that branch wholesale. Do not start
new work on that branch either — this branch is the one unified path now;
treat the sibling branch as a reference to selectively pull from, not a
parallel track to keep extending.

This policy is specifically about `feature/omnifile-v1-ui` — a UI-only
branch with no independent review/test history of its own. It does not
apply to `origin/main`: that's this project's actual mainline, so pulling
and merging it (as Milestone 7 in `HANDOFF.md` did) is normal, expected
integration, not the kind of blind merge this section warns against.

## Where to look next

- `UI_ARCHITECTURE.md` — the frontend in detail
- `CLOUD_ARCHITECTURE.md` — the cloud backend in detail
- `SETTINGS_ARCHITECTURE.md` — the one page that spans both backends most visibly
- `DEVELOPMENT_WORKFLOW.md` — how to actually run/test/contribute day to day
- `omnifile/apps/api_cloud/HANDOFF.md` — milestone history, current state, setup
- `omnifile/apps/api_cloud/adr/` — why each major cloud decision was made
