# OmniFile design principles

Not implementation guidance — principles. Established during the Search
screen's design review (UX → visual design, both approved), meant to
govern every screen from here on, not just Search. When a new feature
seems to call for breaking one of these, that should be a conscious,
stated decision — not something that happens by accident because no one
wrote the rule down.

**How to use this:** before a new screen's visual design is considered
done, check it against this list.

> **Visual-overhaul pass (dated entry, not a running changelog):** a
> deliberate, requested redesign toward the layout/motion/hierarchy language
> of premium AI products (Perplexity, Arc, Linear, Raycast, Notion AI),
> keeping every rule on this page except three, revised on purpose and
> explained where they're stated: the flat "no background wash" rule (see
> **Background**, new section), the opt-in serif setting (now the
> unconditional default, see **Typography**), and — batch 2 of the pass —
> **individual items within a list now read as distinct cards** (Search's
> results, Ask's evidence sources; see **Structure**'s clarified "One
> workspace" bullet and **Cards**). Everything else here — workspace-not-
> dashboard at the *screen* level, search-first, no bounce/spring, frost-
> only-on-overlays for the surfaces that still use frost — still holds.

---

## Structure

- **One workspace, not dashboards.** *At the screen/panel level*: panels
  within a screen read as a single container with an internal separator,
  not independent floating sections. The moment a whole screen looks like
  a grid of unrelated panels, it's drifted toward "dashboard" — OmniFile
  is a workspace. **This is a different claim from item-level cards**
  (visual-overhaul pass): Search's results and Ask's evidence sources are
  now individual `Card`-shaped objects *inside* one still-coherent
  workspace surface (Search: one bordered results container holding a
  two-column card grid, no separate panel; Ask: one scrollable
  evidence-source grid inside one answer block) — many small cards
  representing many results is not the same shape as few large cards
  representing unrelated panels/sections of a screen. If a redesign ever
  makes entire *sections* of a screen (not list items within one section)
  into separate floating cards, that's the dashboard drift this rule
  still warns against.
- **Minimal chrome.** No page title that just repeats what the nav
  already shows. No decoration that doesn't carry information.
- **Progressive disclosure.** Advanced options (filters, retrieval
  strategy, provider settings) stay out of the way until asked for. The
  default view is the common case, not the power-user case.
- **The system is consistent; layouts aren't copy-pasted.** Tokens,
  components, and the principles on this page apply everywhere. Search's
  specific layout — a centered content column, one results surface, a
  preview dialog for the full document — does not. Ask is a conversation,
  not a result set. Library manages a collection, not a single result
  set. Settings is a form. Each screen's layout comes from its own UX
  process; reaching for "just do what Search did" without going through
  that process is exactly the kind of local decision this document exists
  to prevent.
  > **Search Inspector removed** (post-visual-overhaul refinement): the
  > permanent split-pane "list + inspector" layout is gone. Almost
  > everything the Inspector showed at rest (path, modified date, file
  > type) wasn't worth a permanently-visible panel; the two fields that
  > were — a result's location in the document (page/section) and when it
  > was indexed — moved into `DocumentPreviewDialog`'s header, shown only
  > once a result is actually opened. A result card now opens that dialog
  > on a single click instead of requiring a select-then-double-click
  > step, since there's no longer a second pane for a plain click to
  > populate.

## Interaction

- **Search-first.** Search is the front door. The fastest path to any
  document starts there, not through browsing or menus.
- **Keyboard-first.** Every primary workflow must be completable without
  touching the mouse. Mouse interaction is a fully-supported alternative,
  not the assumed default.
- **Context never disappears.** Switching apps, screens, or focus never
  loses the user's place — query, results, selection, scroll position.
- **Inspection over navigation.** Prefer showing more detail in place
  (a preview/inspector pane) over navigating to a new view just to look
  at something.
- **Never interrupt typing.** No layout shift, no focus steal, no modal,
  while the user is actively typing.
- **Never move focus automatically**, except on a screen's initial
  mount. A user's keyboard focus is theirs until they move it.
- **Never hide results while searching.** Stale results stay visible
  (dimmed, not removed) until new ones arrive — no blank flash between
  keystrokes.
- **Status appears only when actionable.** No permanently-visible "all
  good" indicator. If there's nothing to do about it, don't show it.
- **Keyboard shortcuts never conflict with platform conventions.** Don't
  repurpose Tab, Escape, or OS-level shortcuts for app-specific meaning.

## Visual language

- **Typography creates hierarchy.** Weight, size, and case do the work
  that color alone shouldn't have to. Small, uppercase, letter-spaced
  labels are the default way to mark metadata as secondary — not a
  lighter shade of the same size. **Display headings are serif by
  default** (visual-overhaul pass) — see **Typography** below for the
  mechanism and why it's still scoped, not blanket.
- **Brand color is an accent for interactive/actionable/selected states**,
  never applied just because a surface "needs some color" — this still
  holds for buttons, links, active nav, badges. It no longer means "never
  a background wash": the app-wide ambient background (see **Background**
  below) is a separate, deliberate concept from this rule, not an
  exception to it — it's not "decoration added because a surface needed
  color," it's a considered part of the visual identity, applied once at
  the shell level, not per-component.
- **Subtle, professional motion.** No bounce, no spring physics, no
  playful movement — still true even though the *amount* of motion
  increased in the visual-overhaul pass (see **Motion** below for the
  `motion` library note). See the timing table below.
- **Frost is reserved for overlays — not surfaces.** Still true for actual
  frost/glass (`.surface-frost`, `.surface-glass`) — see distribution
  below. The new ambient background (**Background**, below) is a distinct
  concept, not frost repurposed: no blur, no translucency-over-content, just
  a very low-alpha gradient + dot texture sitting behind content.

## Background

Added in the visual-overhaul pass, revised twice since. Two layers, both
applied **once** in `AppShell.tsx` behind `<Outlet/>`, not duplicated per
screen:

1. **The wash** (`.bg-app-ambient`, tokens in `index.css`: `--bg-wash`) — a
   soft radial gradient, brand + cyan hues, ~4–10% alpha depending on theme.
   Genuinely meant to stay near-invisible.
2. **The dot grid** (`.bg-dot-grid` + `.bg-dot-grid-glow`) — a visible,
   describable grid of dots spanning the whole workspace (all of `<main>`,
   every screen, not just Home), whose brighter copy is revealed in a
   radial mask around the cursor. Originally a Home-only hero accent (see
   below); promoted app-wide on request. Unlike the wash, this one is
   *supposed* to be noticeable — the two layers now serve different jobs
   instead of the dot grid being a second, even-fainter copy of the wash's
   own "never describable" rule.

- **Never behind dense content.** Search's result list, Ask's transcript,
  and other information-dense surfaces stay on solid `bg-card`/`bg-surface`
  — both ambient layers live on `<main>`'s own background (as direct,
  non-scrolling children — see the layout note below), and dense panels
  sit on top of them as solid surfaces, the same way they always sat on
  plain `bg-background`.
- **Not a substitute for the brand-color-as-accent rule above** — the wash
  is neutral-ish and decorative; interactive/selected states still use the
  real `--primary`/`--accent` tokens at full strength.
- **Layout note:** `<main>` itself is `relative isolate overflow-hidden`,
  not the scroll container — a separate inner `div` (`h-full w-full
  overflow-y-auto`) scrolls `<Outlet/>`'s content. The dot-grid layers are
  siblings of that inner div, not descendants of it, so they stay pinned
  to `<main>`'s own box regardless of how far a screen's content scrolls.
  Putting them inside the scrolling div instead would have them scroll
  away with the content on any screen taller than the viewport.

**Cursor-reactive layer** (`use-interactive-background.ts`, added after the
visual-overhaul pass): a glow follows the pointer and the dot-grid warps a
few pixels toward it, on the same `.bg-app-ambient` element (`<main>`).

- **Driven by direct `style.setProperty` calls in a `requestAnimationFrame`
  loop, never React state.** A mousemove-driven re-render would touch the
  whole subtree under `<main>` on every pixel of movement; this way only
  the element's own custom properties (`--cursor-x`/`-y`/`-glow`,
  `--dot-shift-x`/`-y`) change, inherited by `.bg-dot-grid`/
  `.bg-dot-grid-glow` below it in the tree. "Only the background should
  move" is enforced structurally, not just visually.
- **Values are lerped toward the raw pointer position, not snapped to
  it** — same "calm motion" reasoning as `lib/motion.ts`'s "no spring, no
  bounce," applied without `motion` itself since this drives CSS custom
  properties rather than transform/opacity on a React-rendered node.
- **`prefers-reduced-motion: reduce` skips the hook entirely** — no
  listeners, no rAF loop. The background then renders exactly as it did
  before this feature existed (the CSS defaults `--cursor-glow: 0`,
  `--dot-shift-*: 0px` on `.bg-app-ambient` make that the resting state
  either way).
- **The halo illuminates the grid, it doesn't paint a separate glow.**
  An earlier version of this layer rendered its own cursor-tracked
  colored gradient blob (a third `background-image` layer on
  `.bg-app-ambient`, using a token called `--cursor-glow-tint`) *in
  addition to* a barely-visible dot layer. Both were retired in favor of
  `.bg-dot-grid-glow`'s mask-revealed brighter dots: one consistent
  "cursor lights up the grid" language instead of two overlapping
  cursor-reactive effects. If a future pass wants a colored glow back,
  that's a real design decision to make explicitly, not something to
  silently reintroduce alongside the grid.
- **`color-mix()` is deliberately avoided for the dot color** (element-level
  `opacity` is used instead) — a `color-mix()` declaration previously
  triggered a real bug in this Tailwind CSS version: the build silently
  emitted a `@supports` progressive-enhancement fallback that corrupted an
  adjacent multi-line comment into invalid CSS, dropping the whole rule
  from the compiled output (present in the raw served text, absent from
  the parsed CSSOM — cost real time to trace). Multi-line comments
  immediately preceding a rule in this codebase's `index.css` should stay
  short as a result; this file's a `@layer utilities` block processed
  through Tailwind's own CSS engine, not a passthrough.

## Cards

Added in the visual-overhaul pass, alongside `components/ui/card.tsx` (no
`Card` primitive existed before it — every card-like surface hand-built
`rounded-lg border border-border/60 bg-card`).

- **Borders are now the exception, not the default.** Prefer `shadow-sm`
  at rest, no border — spacing and elevation separate a card from its
  surroundings, not a hairline. A border is still fine where two adjacent
  same-color surfaces would otherwise be genuinely ambiguous without one.
- **Interactive *destination* cards lift on hover** (`interactive` prop on
  `Card`, or `cardVariants({ interactive: true })` for a non-`Card`
  element like a `Link`) — a 2px rise plus the `--shadow-xl`/
  `--shadow-glow` pairing, driven by `lib/motion.ts`'s `cardHover`
  variant, not a bare CSS `transition`. Static/non-clickable cards stay
  `interactive={false}` (the default) — a lift on something that doesn't
  do anything on click is a lie the UI is telling.
- **Search's `ResultRow` stays `interactive={false}`** even in its
  two-column grid shape (post-visual-overhaul refinement — was a
  single-column stacked list when this rule was first written). `Card`'s
  hover-lift is tuned for a grid of *destinations* you leave the page for
  (Home); a result card here is a fast, repeated in-place action (open the
  preview dialog, keep scanning results) — a translateY on every hover
  while scanning a grid of them reads as busywork, not polish, regardless
  of column count. These rows use `Card` only for its base radius/shadow,
  layering their own selection/hover background treatment (`bg-accent/10`
  + accent bar for selected, `hover:bg-muted/70` otherwise) on top — the
  row itself still reads as an elegant, distinct object, it just doesn't
  move.

## Typography

- **Display headings are serif by default**, via `--font-serif` +
  `[data-heading="display"]` (index.css). Unconditional since the
  visual-overhaul pass — previously an opt-in Settings toggle
  (`serifHeadlines`), removed once the redesign made it the identity
  rather than a preference. This stays unconditional regardless of the
  Settings → Typography switch below: it's a fixed editorial accent on
  hero headlines, not part of the reading-style choice that switch
  controls.
- **Still an explicit opt-in *attribute*, not a blanket `h1`/`h2`
  selector.** Several existing `h1`/`h2` elements are small, uppercase,
  tracked-out section labels (Settings' group headers, `AskAboutCard`'s
  label), not display headings — applying serif there would contradict
  the "small, uppercase, letter-spaced labels" rule above. Only genuinely
  hero-scale text (Home's headline today; more as later screens are
  redesigned) carries `data-heading="display"`.
- **Type scale now goes up to `--text-5xl` (48px)**, added because the
  previous 30px ceiling (`--text-3xl`) read as "slightly bigger body
  text," not a real headline moment.
- **Settings → Typography (Sans Serif ↔ Serif)**: a second, independent
  serif control, added after the visual-overhaul pass — this one is a
  *global reading-style preference*, not the display-heading accent
  above. It switches the semantic `--font-body` token (`:root`, index.css)
  between `--font-sans` and `--font-serif` via `html[data-typography]`,
  which `body`/`html`'s `font-family: var(--font-body)` inherits
  everywhere — so unlike the old `serifHeadlines` toggle, this one
  actually changes body text, labels, and buttons, not just headings.
  Applied by `use-typography.ts` (same one-effect, mount-once shape as
  `use-zoom.ts`) and persisted in `useUIStore`, independent of the
  light/dark theme. `--font-mono` is never touched by it — code and file
  paths stay monospace regardless of which reading style is selected.

## Motion

`motion` (Framer Motion's successor) is a dependency as of the
visual-overhaul pass, alongside `tw-animate-css` (kept — Radix-driven
primitives, e.g. `Disclosure`, `Dialog`, `Tabs`, keep their own
state-driven CSS transitions; `motion` is for orchestrated JS animation:
page/list entrance stagger, card hover, anything with real sequencing).
Shared variants live in `src/lib/motion.ts` (`fadeInUp`, `staggerContainer`,
`cardHover`) — reach for those before writing a new animation from scratch,
same reasoning as the shared `Disclosure`/`Card` primitives. The easing/
duration values there are the JS-array translation of `index.css`'s
`--ease-standard`/`--duration-*` tokens; if those change, update both.
**No spring, no bounce** — carried forward unchanged from before this pass.

## Writing

- **Clear over clever.** No wordplay, no puns, no cute empty-states.
- **Labels are nouns, buttons are verbs.** "Library" names a screen;
  "Open," "Index folder," "Ask" name actions.
- **Never blame the user.** An error is never phrased as something the
  user did wrong, even when, technically, they did.
- **Errors explain what happened, then what to do next.** Never just
  "Something went wrong." State the problem in plain terms, then the
  next step — even if that step is "try again" or "check X."
- **No AI hype, no marketing language, inside the product.** "3 matches
  found," not "OmniFile intelligently discovered 3 highly relevant
  documents for you." The product's confidence shows in what it does,
  not in how it talks about what it does.
- **Confirmations stay short.** One line. No exclamation points.

## Product voice

OmniFile sounds: professional, calm, precise, confident, helpful.

OmniFile never sounds: playful, sarcastic, verbose, or mysterious.

One voice across every surface that produces text — error messages,
indexing status, Ask's generated answers, onboarding, settings copy,
notifications. A user should not be able to tell which part of the
product wrote a given sentence.

## Accessibility

- **Everything is keyboard-reachable.** No control exists for mouse
  users only.
- **Focus is always visible.** Restyled to match the design system, but
  never removed.
- **Color is never the only indicator.** Status, selection, and errors
  pair color with an icon, shape, or text — not color alone.
- **Animations respect reduced motion.** Already a token-level rule (see
  `src/index.css`); stated here as a governing principle too, not just an
  implementation detail.
- **Controls stay desktop-dense.** This is a keyboard-and-mouse desktop
  app, not a touch surface — don't inflate hit targets to mobile scale at
  the cost of information density.
- **Contrast meets WCAG AA**, in both light and dark themes.

---

## Reusable patterns

Established once three screens independently needed the same thing —
documented here so the next screen reuses instead of re-deriving.

- **Collapse/expand → `components/ui/disclosure.tsx`.** Built on Radix
  Collapsible, not hand-rolled `useState` + `ChevronDownIcon`: Settings'
  "Advanced" section, Library's indexing "Settings" panel, and Ask's
  "Evidence-based sources" all used the identical hand-rolled pattern before
  this existed; all three now use the shared primitive. Reach for this any
  time a screen needs a labeled section that starts collapsed.
- **Example/recent query → `components/shared/suggested-query-chip.tsx`.**
  A compact, multi-per-row chip (query text + optional one-line description)
  used for both Home's suggested searches and Search's recent-searches list.
  Lives in `components/shared/`, not one feature's `components/`, because
  it's used by two features — don't add a feature-scoped duplicate.
- **Staggered list entrance → `lib/motion.ts`'s `fadeInUp` +
  `staggerContainer`.** Superseded the original raw `tw-animate-css`
  (`animate-in fade-in-0` + manual `animationDelay` per item) once `motion`
  became a dependency — same 40ms-per-item cadence, now driven by a shared
  variant instead of hand-repeated inline styles. Reach for these two
  variants before writing new entrance motion for a list.
- **Editorial serif headings → `data-heading="display"`.** See
  **Typography**, above — unconditional as of the visual-overhaul pass, no
  longer gated by a Settings toggle.

## Motion timing

| Interaction             | Duration  | Notes                                |
| ------------------------ | --------- | ------------------------------------ |
| Hover                   | 80–120ms  |                                      |
| Selection change        | 120–160ms |                                      |
| Search result update    | —         | Cross-fade only, never a layout jump |
| Sidebar collapse/expand | 180–220ms |                                      |
| Dialog open/close       | 180ms     |                                      |
| List item stagger       | 40ms/item | `lib/motion.ts`'s `staggerContainer`, see Reusable patterns above |

No easing that overshoots (spring/bounce). Everything above collapses to
near-instant under `prefers-reduced-motion` — that's a token-level rule
already, not a per-component decision.

## Frost distribution

| Surface                    | Treatment    |
| -------------------------- | ------------ |
| Main workspace             | Solid        |
| Navigation                 | Solid        |
| Inspector / preview panels | Solid        |
| Search surface             | Solid        |
| Dialogs                    | Subtle frost |
| Command palette            | Subtle frost |
| Context menus              | Subtle frost |

Frost signals "temporary, floating above the workspace" — using it on
permanent structural surfaces (nav, panels) undermines that signal and
just reads as blur for its own sake.

> Resolved (was previously flagged as a discrepancy): `NavRail.tsx` is
> solid `bg-sidebar`, confirmed again during the visual-overhaul pass —
> the redesigned nav (wider, more spacing, new active-pill indicator)
> stays solid too, per the table above.
