# apps/ui — architecture notes

Decisions made while scaffolding the foundation, and why. Update this file
when a decision here changes — it's meant to save the next person from
re-deriving the reasoning.

See [`DESIGN_PRINCIPLES.md`](DESIGN_PRINCIPLES.md) for the cross-screen
visual/interaction rules established during Search's design review —
check new screens against it before their visual design is considered
done.

## Stack

React + TypeScript + Vite + Tauri v2, pnpm, Tailwind v4, shadcn/ui (Radix
primitives), TanStack Query, Zustand, React Router, Vitest + React Testing
Library, Playwright. See the repo's design-discussion history for why each
was chosen over alternatives (Vue/Svelte, Electron, Redux, etc.) — not
repeated here.

## Branding assets (`src/assets/branding/`)

Single source of truth for every brand asset (logo, icon marks, wordmark
lockups) — see that folder's own `README.md`. Nothing else in the
codebase should hold its own copy of a brand asset; import from
`src/assets/branding/index.ts` instead. Generated derivatives (favicon,
Tauri app icons) should eventually be _built from_ this folder, not
maintained as separate manual copies — tracked in
`docs/ENGINEERING_TASKS.md`.

## Design tokens (`src/index.css`)

Two layers, deliberately not one:

1. **Primitive scales** in `@theme` (`--color-brand-500`, `--radius-md`,
   ...) — generate Tailwind utilities.
2. **Semantic tokens** in `:root` / `.dark` (`--background`, `--primary`,
   `--ring`, ...) — what components actually reference.

Components should reach for the semantic layer, never a primitive
directly, so a future visual-design pass can re-point the semantics
(rebrand the palette, adjust dark mode) without touching component code.

The brand-blue and cyan scales are **derived from the real logo**
(`src/assets/branding/omnifile-logo-vertical.png`) — its pixels were
sampled directly and converted to OKLCH, not guessed. `index.css`'s
header comment has the exact source swatches and reasoning (notably: the
primary blue anchors on the wordmark's readable "Omni" blue, not the ring
mark's much more saturated, near-neon core blue). Exact values may still
move during the visual-design pass; what's fixed now is that they trace
back to the real mark. Semantic/status colors (success/warning/danger)
stay intentionally distinct hues from the brand accent — see the
`index.css` comment on that block.

### Frost vs. glass

Two distinct surface treatments, not one "glass" effect applied broadly:

- `.surface-frost` — subtle, near-opaque, low blur. A depth cue, not a
  visual effect. **Not currently used anywhere in the shipped UI** — the
  nav rail was corrected to solid (`bg-sidebar`, no blur) during Search's
  design review; see `DESIGN_PRINCIPLES.md`'s frost distribution table.
  The class stays defined for whatever surface earns it next, but nothing
  should reach for it without checking that table first.
- `.surface-glass` — stronger blur + translucency. Reserved for
  `DialogContent` (and anything built on it, like the command palette) —
  never dropdown menus or selects, where translucency would hurt
  legibility of dense text.

If a new overlay needs a background treatment, default to frost; only
reach for glass if it's a dialog-class surface the design brief explicitly
called out (overlays, dialogs, command surfaces).

## Routing: hash-based, not browser history

`src/app/router.tsx` uses `createHashRouter`, not `createBrowserRouter`.
A packaged Tauri app serves the frontend from a custom protocol, not an
HTTP server that can be configured with an SPA fallback for deep-link
refreshes. Hash routes (`#/search`) work unconditionally regardless of how
the static bundle is served — the right trade for a native app with no
URLs to share. Revisit only if a browser-hosted deployment (see the
Drive/web discussion) makes shareable URLs a real requirement.

## The platform boundary (`src/lib/platform/`)

Feature code never imports Tauri or browser APIs directly — it depends on
the `PlatformAdapter` interface (`types.ts`) and gets an implementation
(`tauri.ts` or `web.ts`) from `index.ts`, resolved at runtime via
`@tauri-apps/api/core`'s `isTauri()`. This is what lets a web/Drive
deployment exist later without touching feature components — see
`ENGINEERING_TASKS.md` #8.

## The API boundary (`src/lib/api/`)

Same pattern, one layer up: feature code depends on `OmniFileApiClient`
(an interface) and `apiClient` (one instance), never on `mock-client.ts`
or `fixtures.ts` directly. `apps/api` doesn't exist yet, so `apiClient` is
currently `createMockClient()`. See `lib/api/README.md` for the full
rationale and the swap-to-real-backend steps, and `ENGINEERING_TASKS.md`
#5–7 for what the real backend still needs to define.

## Husky in a Python-root monorepo

This repo's root is a Python project (`pyproject.toml`, no root
`package.json`) — `apps/ui` is the only Node package. Git hooks are always
resolved relative to the repository root regardless of where the JS
package lives, so `.husky/pre-commit` lives at the **repo root**
(`/.husky/pre-commit`), not inside `apps/ui`. It checks whether any staged
files are under `omnifile/apps/ui/` before doing anything, so a
pure-Python commit never needs pnpm installed.

**One-time manual step required** (deliberately not automated by a
`prepare` script, and not run by this scaffold): from the repo root,

```sh
git config core.hooksPath .husky
```

This wasn't wired into an npm lifecycle script for two reasons: (1) it's a
git config change, which tooling shouldn't make silently on someone's
behalf, and (2) an npm `prepare` script runs with its cwd set to `apps/ui`,
which would create `.husky/` in the wrong place relative to the repo root
Git actually expects — the cwd mismatch inherent to a subdirectory JS
package is easier to sidestep with one manual command than to paper over.

## Playwright vs. Tauri e2e

`playwright.config.ts` runs against the Vite dev server (a web page) — it
cannot drive the packaged native shell. That's fine for this foundation
pass (one smoke test, deliberately not built out). Testing the actual
Tauri window later needs `tauri-driver` + WebDriverIO, a different tool
with a different setup; don't try to extend the Playwright config to cover
it.

## Known dev-only artifact: cmdk + React 19 StrictMode

Opening the command palette logs a caught-and-recovered
`TypeError: Cannot read properties of undefined (reading 'subscribe')` in
the dev console. Root-caused: `cmdk`'s internal store initialization is
sensitive to React 19 StrictMode's intentional double-invocation of
component bodies in development; React retries the render and recovers
silently. **Confirmed absent from a production build** (`pnpm build` +
`pnpm preview`) — StrictMode's double-invoke behavior is dev-only
regardless of whether `<StrictMode>` wraps the tree, so this never reaches
a real user. Left as-is rather than removing StrictMode (which would trade
a cosmetic console warning for losing StrictMode's value everywhere else)
or vendoring a patched `cmdk`. Worth revisiting if a `cmdk` release
upstream fixes it.

Separately: the generated `command.tsx` from the shadcn registry didn't
wrap `CommandDialog`'s children in cmdk's `<Command>` root at all — a
registry bug, not a version issue, and the actual cause of the crash
before the wrap was added. Already fixed in this tree; worth checking if a
future `shadcn` CLI update reintroduces it.

## Search implementation notes

Built against the approved Search Visual Language v1.0 (`features/search/`).
A few decisions worth knowing before touching this code or building Ask:

- **The workspace split uses `react-resizable-panels` directly**
  (`SearchWorkspace.tsx`), not a hand-rolled drag implementation. Split
  position persists via the library's own `useDefaultLayout` hook
  (`localStorage`, keyed `"search-workspace"`) — not custom code. If Ask
  or Library ever need a similar split, reuse this pattern rather than
  re-deriving it.
- **Search query text is session-persisted via a small Zustand store**
  (`features/search/state/search-store.ts`), deliberately _not_ local
  `useState`. Plain component state can't survive navigating to another
  screen and back (the route unmounts `SearchPage`); this is the one
  piece of Search state that genuinely needs to outlive the component,
  per `DESIGN_PRINCIPLES.md`'s "context never disappears." Selection and
  scroll position are **not** persisted the same way — they re-derive
  deterministically (top result selected) once the query is restored and
  TanStack Query serves results back from cache.
- **`SearchResult` needed two INFERRED fields added that aren't on the
  backend's actual dataclass**: `path` (the UI cannot render a result
  without a filename; the backend's `SearchResult` has no path field at
  all today — see `lib/api/types.ts`'s comment) and optional
  `modifiedAt`/`indexedAt` (shown in the inspector per the approved
  design; no backend metadata join produces these yet). Tracked as
  `ENGINEERING_TASKS.md` #9 — flag this to whoever designs `apps/api`'s
  search endpoint before assuming the frontend will just figure it out.
- **Test environment quirks, not real bugs** (both cost real debugging
  time — recorded so they aren't rediscovered):
  - JSDOM has no `ResizeObserver`, which `react-resizable-panels`
    requires to mount at all. A no-op stub lives in `src/test/setup.ts`.
  - This project's browser-automation tooling's synthetic arrow-key
    action performs OS-level focus navigation rather than dispatching a
    real `ArrowDown` keydown, which briefly looked like a genuine
    focus-stealing bug in the resizable handle. Confirmed via directly
    dispatched `KeyboardEvent`s in a live browser (not just JSDOM) that
    the actual keyboard model is correct. `SearchPage.test.tsx` uses
    `fireEvent.keyDown` for exactly this reason, with the reasoning
    inline.
