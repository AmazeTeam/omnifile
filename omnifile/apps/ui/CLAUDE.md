# CLAUDE.md

# OmniFile - Claude Code Instructions

## Before Any Implementation

1. Read the `docs/` folder first.
2. Read `README.md` and `CHANGELOG.md`.
3. Understand the existing architecture before changing code.
4. Reuse existing components whenever possible.
5. Do not duplicate functionality.

---

## Development Rules

- Follow the existing architecture.
- Keep solutions simple.
- Prefer extending existing modules over creating new ones.
- Keep Desktop and Cloud implementations separate.
- Do not introduce unnecessary abstractions.
- Think through the UX before coding.

---

## Documentation

Documentation is part of the implementation.

For every meaningful change:

- Update the relevant document in `docs/`.
- Document architectural decisions.
- Keep documentation synchronized with the code.

A task is not complete until documentation is updated.

---

## Testing

Before finishing:

- Build successfully.
- Run relevant tests.
- Verify the feature in the real application whenever possible.

Do not rely only on code inspection.

---

## Debugging

Use evidence, not guesses.

Order:

1. Reproduce the issue.
2. Check DevTools Console.
3. Check Network.
4. Check backend logs.
5. Find root cause.
6. Implement fix.
7. Verify.

---

## Git

- Commit locally.
- Do not push unless explicitly instructed.
- Do not create PRs unless explicitly instructed.

---

## Code Quality

- Keep code readable.
- Reuse existing code.
- Avoid duplicate logic.
- Avoid overengineering.
- Maintain consistency with the existing codebase.

---

## UI / UX

- Reuse the existing design system.
- Every UI element must have a purpose.
- No placeholder or decorative functionality.
- Improve existing workflows instead of duplicating them.

---

## Definition of Done

A task is complete only when:

- Implementation is complete.
- Tests/build pass.
- Documentation is updated.
- The feature has been verified in the real application.
- No unnecessary complexity has been introduced.
```