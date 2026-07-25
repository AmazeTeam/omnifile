# Session handoff — Search implemented, Ask not started

> **Superseded — kept as history, not current state.** As of the cloud
> Milestone 4, this app is also the cloud frontend: Ask, Library, and a
> real Settings page (Cloud / Connections) all now exist, and a backend-mode
> toggle switches the whole app between desktop's `apps/api` and cloud's
> `apps/api_cloud`. Milestone 5 then ported Settings' theme/AI-provider
> sections in from a sibling branch (`feature/omnifile-v1-ui`) and merged
> them with Cloud/Connections into one page. For current state, see
> [`omnifile/apps/api_cloud/HANDOFF.md`](../../api_cloud/HANDOFF.md)'s
> Milestone 4 and 5 sections. This file's original content (below) is left
> as-is for historical context on Search's original implementation session.

Written at the end of the session that scaffolded `apps/ui` and shipped
Search. Read this first if you're picking up the work cold — it's meant
to be self-contained.

## Repository state at handoff

```
branch: main
HEAD:   0eac041e4c28faf13dd4fcd3e7142c1fa2397ebf
```

Nothing has been committed by any agent session — `git status --short`
shows the entire `apps/ui` scaffold plus `.github/`, `.husky/`, `.claude/`
as untracked, and `apps/ui/package.json` / the deleted stub
`apps/ui/src/index.html` as the only tracked-file changes. **Committing
is the user's call, not something to do automatically.**

One thing to flag: `Horizontal_Logo.png` appeared at the repo root
(untracked) during the session, alongside the `Vertical_Logo.png` already
incorporated into `src/assets/branding/`. It has **not** been added to
the branding folder or used anywhere. If it's a real second brand asset,
it should follow the same path `Vertical_Logo.png` did (copy into
`src/assets/branding/`, export from `index.ts`) — but confirm with the
user first; it may just be a stray file.

## What's implemented

- **Full foundation scaffold**: React + TypeScript + Vite + Tauri v2,
  Tailwind v4, shadcn/ui (Radix), TanStack Query, Zustand, React Router
  (hash-based), Vitest + RTL, Playwright (config only), ESLint + Prettier,
  Husky + lint-staged, GitHub Actions CI. All documented in
  `ARCHITECTURE.md`.
- **Real design tokens** derived from the actual logo
  (`src/assets/branding/omnifile-logo-vertical.png`), sampled and
  converted to OKLCH — not placeholders.
- **Search — fully implemented and verified**, not a placeholder:
  `SearchBar`, `ResultsList`/`ResultRow` (grouped by file, highlighted
  matches), `InspectorPanel`, `SearchWorkspace` (resizable, persisted
  split), full keyboard model, every state in the approved state matrix
  (empty library, idle, results, no-results→Ask pivot, indexing banner,
  backend-unavailable, search error, stale-results-stay-visible).
- **Ask, Library, Settings**: still the original bare `PlaceholderScreen`
  from the foundation pass. Untouched.

## Frozen design decisions (do not re-litigate without going back through review)

- **Search's interaction model and visual language are approved and
  frozen** — see the two design artifacts referenced in the conversation
  that produced them (UX & IA doc, then the high-fidelity visual design
  doc, both explicitly marked APPROVED). `docs/DESIGN_PRINCIPLES.md` is
  the durable, cross-screen record of what those reviews established —
  treat it as the spec, not the original artifacts.
- Key frozen calls: one workspace (not floating cards), split-pane
  list+inspector, keyboard-first with selection decoupled from DOM focus,
  session state persists across navigation, frost reserved for
  overlays/dialogs/command-palette only (**not** structural surfaces —
  see the NavRail note below), 58px search field, grouped same-file
  results, single-click-selects/second-click-opens.
- **`CONTRIBUTING.md` states the enforcement rule**: implementation
  follows the approved spec; it doesn't redesign during implementation.
  Deviations required by real constraints go back through design review
  before merging.

## API/backend gaps discovered during implementation

All tracked in `docs/ENGINEERING_TASKS.md` (now 9 items, was 8 at the
start of this session). The one found while building Search specifically:

- **`SearchResult` has no `path` field on the real backend dataclass**
  (`omnifile/modules/shared/schemas.py`) — the Streamlit prototype
  resolves filenames with a separate per-result `MetadataDB` lookup. The
  frontend's `SearchResult` type adds `path` (required) and optional
  `modifiedAt`/`indexedAt` as clearly-marked INFERRED fields. **Whoever
  designs `apps/api`'s search endpoint needs to decide whether to join
  this server-side or leave the frontend doing N+1 lookups** — see
  `ENGINEERING_TASKS.md` #9.

## Known limitations (not bugs — intentionally out of scope)

- Filters (file type / date / source) are designed-for but not built —
  scoped pending confirmation of what `apps/api` will actually support
  filtering on.
- No real backend exists, so `apiClient` is `createMockClient()`
  throughout. Every Search interaction is against fixtures.
- `Open`/`Reveal` on the web platform adapter correctly throw
  `NotSupportedError` (surfaced as a toast) — there's no Tauri runtime in
  a browser dev session, so this is expected, not broken.
- Bundle size warning at build (~540KB main chunk) — not addressed;
  code-splitting is a later concern, not a Search-implementation one.

## Architectural decisions worth knowing before extending this code

- **Resizable panels**: `react-resizable-panels` directly, with its own
  `useDefaultLayout` hook for persisted split position — not custom drag
  code. Reuse this pattern if Ask or Library need a similar split.
- **Session-persisted query**: a small Zustand store
  (`features/search/state/search-store.ts`), used _only_ because plain
  `useState` can't survive the route unmounting `SearchPage` on
  navigation. Not a general pattern to reach for — most feature state
  should stay local.
- **Platform/API boundaries**: feature code depends only on
  `PlatformAdapter` and `OmniFileApiClient` interfaces, never on
  `tauri.ts`/`web.ts` or `mock-client.ts`/`fixtures.ts` directly. See
  `ARCHITECTURE.md`'s "platform boundary" / "API boundary" sections.

## Temporary workarounds

- **JSDOM has no `ResizeObserver`** (required by `react-resizable-panels`
  to mount) — a no-op stub lives in `src/test/setup.ts`. Not a hack
  around a bug, just filling a real JSDOM gap.
- **`SearchPage.test.tsx` uses `fireEvent.keyDown` instead of
  `userEvent.keyboard`** for arrow-key selection tests. This project's
  browser-automation tooling's arrow-key action does OS-level focus
  navigation rather than dispatching a real `ArrowDown` event, which
  briefly looked like a real focus-stealing bug. It isn't — verified via
  directly-dispatched `KeyboardEvent`s in a live (non-JSDOM) browser that
  the actual keyboard model works correctly. Full reasoning is inline in
  both the test file and `ARCHITECTURE.md`.

## Discrepancies found between implementation and documentation

One was found and **fixed** during this session, not left open:
`ARCHITECTURE.md` said the nav rail used `.surface-frost`; the actual
`NavRail.tsx` did too, at the time that doc section was written. Design
review later corrected the frost distribution (navigation should be
solid), the code was fixed accordingly, but the doc wasn't updated until
this handoff pass. **Now consistent** — if you find `ARCHITECTURE.md`
and the code disagreeing again, trust the code and fix the doc, not the
other way around, then check `DESIGN_PRINCIPLES.md`'s frost table for
which is actually correct.

## Documentation status (confirmed current as of this handoff)

| File                        | Status                                                                               |
| --------------------------- | ------------------------------------------------------------------------------------ |
| `README.md`                 | Current — dev setup/verify commands, unaffected by Search work                       |
| `CONTRIBUTING.md`           | Current — the implementation-discipline rule still holds                             |
| `docs/ARCHITECTURE.md`      | Updated this session — frost/NavRail fix + new "Search implementation notes" section |
| `docs/DESIGN_PRINCIPLES.md` | Current — this is the frozen cross-screen spec; no changes needed                    |
| `docs/ENGINEERING_TASKS.md` | Updated this session — added #9 (`SearchResult` path gap)                            |

## Verified health at handoff

From `apps/ui`: `pnpm lint` (0 errors, 4 pre-existing warnings in
shadcn-generated files — accepted, not fixed on purpose),
`pnpm format:check` (clean), `pnpm build` (clean, one bundle-size
advisory), `pnpm test` (20/20 passing across 6 files). All four were run
immediately before writing this document.

## Stopping point

- **Last completed task**: Search implementation, fully built, tested,
  and browser-verified against the approved design.
- **Intentionally not started**: Ask, Library, Settings — no UX work, no
  visual design, no implementation. `apps/api` (the real backend) —
  explicitly out of this session's scope throughout.
- **First task for the next session**: **Ask UX & Information
  Architecture** — the same process used for Search (UX proposal → design
  review → refinement → high-fidelity visual design → its own review →
  implementation). Do **not** start implementing Ask directly. Ground the
  UX proposal in what's real: Ask's actual backend
  (`AnswerService`/`answer_service.py`) supports streaming, citation
  resolution, and a no-context refusal — already described in this
  project's earlier codebase audit if you need to re-derive it, but the
  short version is real citations exist server-side; don't guess at that
  shape the way `SearchResult.path` had to be guessed.
