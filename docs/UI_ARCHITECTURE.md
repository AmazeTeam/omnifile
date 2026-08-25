# UI Architecture

`omnifile/apps/ui` is **the one frontend** for OmniFile — desktop and cloud
both. There is no separate cloud UI: the same React app talks to either
backend depending on a runtime toggle. This document explains how that
works and how the codebase is organized. For the desktop app's original
scaffold decisions (Tailwind tokens, frost/glass surfaces, routing choice),
see [`omnifile/apps/ui/docs/ARCHITECTURE.md`](../omnifile/apps/ui/docs/ARCHITECTURE.md)
— that file predates the cloud integration and stays focused on visual/
interaction design; this file covers the app/data-layer architecture,
including the cloud integration.

## Stack

React 19 + TypeScript + Vite + Tauri v2, Tailwind v4, shadcn/ui (Radix
primitives), TanStack Query, Zustand, React Router (hash-based —
`createHashRouter`, required because a packaged Tauri app serves from a
custom protocol with no SPA-fallback HTTP server), Vitest + React Testing
Library, Playwright (smoke-level, against the Vite dev server only).

## Entry point and structure

```
src/
  main.tsx                 -> App.tsx -> app/providers.tsx (theme, query client)
  app/
    router.tsx              4 routes: /search /ask /library /settings
    layout/AppShell.tsx      nav rail + routed content + command palette
  features/
    search/  ask/  library/  settings/
      components/  hooks/  routes/  state/
  lib/
    api/                     the backend boundary -- see below
    platform/                Tauri-vs-web boundary (unrelated to backend mode)
  components/
    ui/                      shadcn primitives
    shared/                  cross-feature building blocks (EmptyState, ErrorState, StatusBadge, ...)
```

Each `features/<name>/` follows the same shape: `routes/` (the page),
`components/` (feature-local UI), `hooks/` (data-fetching/business logic),
`state/` (Zustand, only for client-only state — see below). This is the
pattern every new feature should follow, including cloud-specific ones
(`features/settings/components/{AccountStatus,CloudModeToggle,
DriveConnectionCard}.tsx`, `features/library/components/CloudIndexPanel.tsx`).

## The backend-mode boundary — how one UI serves two backends

**`lib/api/backend-mode.ts`** is the single place that decides which
backend origin the app talks to:

```ts
useBackendModeStore   // Zustand, persisted -- { cloudModeEnabled, setCloudModeEnabled }
getApiBaseUrl()        // non-reactive read, for plain fetch helpers
useApiBaseUrl()         // reactive read, for components
```

Desktop: `http://127.0.0.1:8000` (`apps/api`). Cloud:
`http://localhost:1420` is the *frontend's own* origin — the cloud
*backend* is `http://localhost:8001` (`apps/api_cloud`). Both defaults are
overridable via `VITE_API_BASE_URL`/`VITE_CLOUD_BASE_URL`.

Every `lib/api/real-*.ts` file calls `getApiBaseUrl()` instead of hardcoding
a URL. This replaced an earlier pattern where each file had its own
hardcoded fallback — **do not reintroduce a hardcoded `API_BASE_URL` in a
new file**; import `getApiBaseUrl` instead. Cloud requests additionally need
`credentials: "include"` (the session cookie must ride along cross-origin);
desktop requests don't need it but it's harmless to always include.

## The API client boundary

`lib/api/client.ts` defines `OmniFileApiClient`, the one interface feature
code depends on (`search`, `ask`, `getBackendHealth`, `listSources`,
`indexFolder`). `lib/api/index.ts` wires the real instance. Feature code
**never** imports a `real-*.ts` file or `mock-client.ts` directly — always
through `apiClient` from `lib/api`.

Cloud-only concerns that don't fit this shared interface (sign-in, Drive
connection, cloud-specific indexing) get their **own** modules instead of
being forced into `OmniFileApiClient`:
`real-cloud-account.ts` (`/me`, `/auth/logout`, `/drive/status`,
`/drive/folder`), `real-cloud-index.ts` (cloud `/index`, `/index/status`),
`real-settings.ts` (desktop-only `/settings`). Components that need these
call them directly (see `features/settings/hooks/*`,
`features/library/hooks/use-cloud-index.ts`) — this is deliberate: forcing
every cloud-only concept through the desktop-shaped `OmniFileApiClient`
would be the "fake parity" this project explicitly avoids (see
`DESKTOP_CLOUD_INTEGRATION.md`).

## State management convention

- **TanStack Query**: anything that comes from a backend, cloud or desktop
  (search results, Ask streams, backend health, cloud account, Drive
  connection, settings). Query keys used today: `["backend-health"]`,
  `["cloud-account"]`, `["drive-connection"]`, `["cloud-index-status"]`,
  `["settings"]`, `["index-file-count"]`.
- **`useLibraryStore` is not evidence that anything is indexed.** It records
  folders added through *this client's* Add-folder button, plus files/folders
  indexed via Ask's "Index this file/folder" action (`features/library/lib/
  begin-indexing.ts`'s `beginIndexingSource`, shared by both entry points so a
  source behaves identically either way) — and nothing else, so it is empty
  for an index built by the CLI worker or restored from a dump.
  "Is there anything to search?" belongs to
  `features/library/hooks/use-indexed-file-count.ts`, which reads
  `indexedFiles` (the permanent metadata count) from `GET /index/status`;
  `useHasIndexedContent` ORs the two so a folder mid-first-run still doesn't
  flash the empty state. Gating an empty state on the store alone is the bug
  that told users with a populated index that it was empty.
- **Zustand**: client-only state that must survive navigation or a reload —
  `useUIStore` (nav collapse, zoom, the "Editorial headings" serif setting —
  all `persist`-wrapped, so they also survive an app restart),
  `useLibraryStore` (desktop's local Source list — a frontend-only concept,
  no backend equivalent), `useBackendModeStore` (cloud/desktop toggle),
  `features/search/state/search-store.ts` (query text + the source-type
  filter, **not** `persist`-wrapped — deliberately in-memory only, surviving
  navigation within a session but not a restart, per its own doc comment),
  `features/search/state/recent-searches-store.ts` (the one piece of Search
  state that *is* `persist`-wrapped — a separate store from
  `search-store.ts` on purpose, so the "session-only by design" comment on
  that store stays true rather than becoming a stale claim once one field in
  it started surviving restarts). Not a place to cache backend data — that's
  Query's job.
- **Plain `useState`**: everything else. Most component state should stay
  local; reach for Zustand only when a value genuinely needs to outlive the
  component (documented per-store, e.g. search-store.ts's comment on why
  query text is the one piece of Search state that needs it).

## Mode-dependent rendering

Two screens render different bodies depending on `cloudModeEnabled`:

- **Settings** (`features/settings/routes/SettingsPage.tsx`): General
  (theme) and Connections always render; LLM/Advanced (LLM provider
  settings) render **only** in desktop mode — `apps/api_cloud` has no
  `/settings` route. See `SETTINGS_ARCHITECTURE.md`.
- **Library** (`features/library/routes/LibraryPage.tsx`): desktop mode
  renders the existing multi-source list (`useLibrary`,
  `LibrarySourceRow`); cloud mode renders `CloudIndexPanel` instead — one
  connected Drive folder, one index action, live status. These are
  **structurally different components**, not one component with scattered
  `if (cloudModeEnabled)` branches sprinkled through shared JSX — keep it
  that way; the two modes' Library concepts (multi-source vs. single-Drive-
  folder) are different enough that forcing one component to represent both
  would be the over-engineering this project avoids.

**Search and Ask render identically in both modes** — zero mode-specific
code in either page. This is the intended shape for anything that's
genuinely the same experience regardless of backend: depend only on
`apiClient`/a `real-*.ts` module that already resolves through
`backend-mode.ts`, and the mode-agnostic page needs to know nothing about
which backend is active.

**Known gap, not a bug:** a search result's Inspector actions (Open, Reveal
in Folder, Copy Path) are the same three in both modes because that's all
`PlatformAdapter` (`lib/platform/`) exposes today — there is no
cloud-specific "Open in Google Drive" / "Copy Link" action anywhere in the
codebase to wire in. Cloud search results' `path` is whatever the desktop
platform adapter's `openFile`/`revealFile` were built for (a real local
path); it hasn't been audited for what that actually resolves to for a
Drive-backed result. Don't add Drive-specific actions without first
building the capability (a real Drive `webViewLink` surfaced through
`apps/api_cloud`'s search response) — a button with no backing action is
worse than no button.

## Testing

`pnpm build` (tsc + vite build), `pnpm lint` (eslint — 4 pre-existing
warnings in shadcn-generated files are accepted, not fixed on purpose),
`pnpm test` (vitest, unit-level: hooks, lib functions, a couple of full-page
tests), `pnpm e2e` (Playwright, smoke-level only, against the Vite dev
server — cannot drive a packaged Tauri window, see
`omnifile/apps/ui/docs/ARCHITECTURE.md`'s note on why).

`pnpm format:check` currently reports drift across ~105 files including
ones nobody has touched recently (`vite.config.ts`, `tsconfig.json`) —
pre-existing, likely a Prettier-version or CRLF/LF mismatch from the
Windows checkout this was built on, not something any single change caused.
Not yet root-caused; don't be alarmed by it, and don't try to fix it by
reformatting the whole tree in an unrelated change.
