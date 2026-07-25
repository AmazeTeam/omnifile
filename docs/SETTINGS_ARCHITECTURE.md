# Settings Architecture

One page, `apps/ui/src/features/settings/routes/SettingsPage.tsx`, spanning
both backends — the clearest example in the codebase of the desktop/cloud
integration policy in `DESKTOP_CLOUD_INTEGRATION.md`. This document explains
its structure and, importantly, *why* it looks the way it does — its
sections have two different origins that aren't obvious from reading the
file alone.

## Origin story (read this before changing the file)

This page's General/AI/Advanced sections were **not** built as part of the
cloud work. They were ported from a sibling branch,
`feature/omnifile-v1-ui`, which built a full desktop Settings experience in
parallel with (not before, not after — *alongside*) the cloud milestones on
this branch. The Cloud/Connections section, in contrast, was built directly
on this branch as part of the cloud milestones.

They were merged into one file deliberately — not left as two competing
implementations, not one overwriting the other. If you're wondering why the
file has both a Google-Drive-paste-a-link section and an Ollama-base-URL
input, that's why: it's one product's Settings page, assembled from two
lines of work that were solving different halves of the same problem.

## The four sections

```
General                    <- mode-agnostic, no backend needed
  Theme (light/dark/system)

Cloud / Connections         <- cloud mode only shows sign-in/Drive UI
  Cloud mode toggle          (always visible, in both modes)
  Account status              (cloud mode only)
  Drive folder connection     (cloud mode only)

AI                          <- desktop mode only (no cloud /settings route)
  Provider (Groq / Ollama)
  Model, API key status / base URL
  Temperature
  Test connection

Advanced                    <- desktop mode only, collapsed by default
  Max answer tokens
  Context budget
  Default results (top_k)
```

**Gating logic**, in the component:

```tsx
const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
const backendDown = !health.isLoading && !health.data?.reachable;

// General: always rendered.
// Cloud/Connections: CloudModeToggle always rendered; AccountStatus and
//   DriveConnectionCard only when cloudModeEnabled.
// AI / Advanced: only when !cloudModeEnabled && !backendDown && draft exists.
```

## Why AI/Advanced is desktop-only

`apps/api_cloud` has no `/settings` route. Cloud's AI configuration
(provider, model, generation parameters) is process-wide today, not
per-user-editable — building a cloud equivalent is real future work, not
something this page fakes by showing controls that would just 404. If you
add a cloud settings endpoint later, the natural extension is a third
gating condition (desktop AI section vs. a new cloud AI section), not
merging the two into one set of fields — see
`DESKTOP_CLOUD_INTEGRATION.md`'s decision framework: this is a case where
the underlying *concept* (LLM configuration) is shared, but the
*mechanism* differs enough (per-user cloud config vs. process-wide desktop
config) that the two should likely stay separate components even after
cloud gets its own settings.

## Backend surfaces

**Desktop** (`apps/api/routes/settings.py`):
`GET /settings`, `POST /settings` (updates `GenerationConfig`/
`RetrievalConfig.default_top_k` live and **actually rebuilds the running
`AnswerService`** — not a value nobody reads; a lowered max-tokens visibly
truncates a real Ask answer, confirmed on the source branch), `POST
/settings/test-connection` (a real round-trip to the configured LLM).
`WorkerConfig.embedding_model_name` is deliberately **not** exposed —
changing it invalidates every existing vector, an operational decision, not
a settings toggle.

**Cloud** (`apps/api_cloud/routes/drive.py`):
`GET /drive/status`, `POST /drive/folder` — see `CLOUD_ARCHITECTURE.md` for
the full Drive connection model. Not a settings CRUD in the same shape as
desktop's — folder selection is storage only, doesn't touch indexed data
(only `POST /index`, triggered from Library, does that).

## Frontend files

| File | Role |
|---|---|
| `real-settings.ts` | Desktop-only: `getSettings`/`updateSettings`/`testConnection`, via `backend-mode.ts`'s `getApiBaseUrl()` |
| `real-cloud-account.ts` | Cloud-only: `getCloudAccount`/`cloudLogout`/`cloudLoginUrl`/`getDriveConnection`/`connectDriveFolder` |
| `features/settings/hooks/use-cloud-account.ts` | TanStack Query wrapper, `enabled: cloudModeEnabled` |
| `features/settings/hooks/use-drive-connection.ts` | TanStack Query + mutation, `enabled: cloudModeEnabled && account !== null` |
| `features/settings/components/{AccountStatus,CloudModeToggle,DriveConnectionCard}.tsx` | Cloud UI, each independently gated |

## If you're extending this page

- Adding a desktop-only field: extend `Settings`/`SettingsIn`/`SettingsOut`
  in both `real-settings.ts` and `apps/api/routes/settings.py` together —
  they must stay in sync by hand (no OpenAPI codegen yet, see
  `real-settings.ts`'s docstring).
- Adding a cloud-only field: extend `DriveConnection`/`CloudUser` and their
  backend counterparts in `apps/api_cloud/routes/drive.py` /
  `auth.py`, following the same pattern.
- Adding something mode-agnostic (like theme): add it to the General
  section, unconditionally rendered, no backend call needed if possible.
- Do not add a third "track" — if a new setting needs both a desktop and a
  cloud implementation, treat that as two features sharing a section
  heading, not one implementation trying to serve both.
