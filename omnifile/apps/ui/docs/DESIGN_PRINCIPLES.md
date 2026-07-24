# OmniFile design principles

Not implementation guidance — principles. Established during the Search
screen's design review (UX → visual design, both approved), meant to
govern every screen from here on, not just Search. When a new feature
seems to call for breaking one of these, that should be a conscious,
stated decision — not something that happens by accident because no one
wrote the rule down.

**How to use this:** before a new screen's visual design is considered
done, check it against this list.

---

## Structure

- **One workspace, not dashboards.** Panels within a screen read as a
  single container with an internal separator, not independent floating
  cards. The moment a screen looks like a grid of cards, it's drifted
  toward "dashboard" — OmniFile is a workspace.
- **Minimal chrome.** No page title that just repeats what the nav
  already shows. No decoration that doesn't carry information.
- **Progressive disclosure.** Advanced options (filters, retrieval
  strategy, provider settings) stay out of the way until asked for. The
  default view is the common case, not the power-user case.
- **The system is consistent; layouts aren't copy-pasted.** Tokens,
  components, and the principles on this page apply everywhere. Search's
  specific layout — split-pane, list + inspector — does not. Ask is a
  conversation, not an inspector. Library manages a collection, not a
  single result set. Settings is a form. Each screen's layout comes from
  its own UX process; reaching for "just do what Search did" without
  going through that process is exactly the kind of local decision this
  document exists to prevent.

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
  lighter shade of the same size.
- **Brand color is an accent, not decoration.** Reserved for
  interactive/actionable/selected states. Never a background wash, never
  applied just because a surface "needs some color."
- **Subtle, professional motion.** No bounce, no spring physics, no
  playful movement. See the timing table below.
- **Frost is reserved for overlays — not surfaces.** See distribution
  below. If a user notices the blur, it's too strong.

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

## Motion timing

| Interaction             | Duration  | Notes                                |
| ----------------------- | --------- | ------------------------------------ |
| Hover                   | 80–120ms  |                                      |
| Selection change        | 120–160ms |                                      |
| Search result update    | —         | Cross-fade only, never a layout jump |
| Sidebar collapse/expand | 180–220ms |                                      |
| Dialog open/close       | 180ms     |                                      |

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

> **Known discrepancy (as of Search's design review):** the foundation
> scaffold's `NavRail.tsx` currently applies `.surface-frost`. Per the
> table above, navigation should be solid. Fix this when implementation
> next touches the shell — don't let it stand as an unexamined exception.
