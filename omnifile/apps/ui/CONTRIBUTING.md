# Contributing to apps/ui

## Implementation follows approved design — it doesn't redesign it

The Search screen (and every screen after it) goes through UX review,
then visual design review, before any implementation starts. Once a
screen's visual design is marked **approved** — see the published design
docs and [`docs/DESIGN_PRINCIPLES.md`](docs/DESIGN_PRINCIPLES.md) — that
spec is the implementation target, not a starting point for further
iteration in code.

Concretely:

- **The approved visual specification is the implementation target.**
  Build to it, including states (hover, selected, focus, loading) and
  the layout structure it documents.
- **Don't redesign a screen while implementing it.** If something in the
  spec turns out to be awkward, unclear, or missing a case once you're
  actually building it, that's real signal — but it doesn't get silently
  resolved with a local decision in the component.
- **If an implementation constraint requires a UX or visual change, that
  change goes back through design review before merging.** Not after.
  A screen that quietly drifted from its approved spec during
  implementation is a bug in process, not a shipped improvement.

This isn't bureaucracy for its own sake — it's what keeps four screens
(Search, Ask, Library, Settings) built by however many people, over
however long, from drifting into four different visual languages. See
`docs/DESIGN_PRINCIPLES.md` for the principles every screen — approved
spec or not — is expected to hold to.
