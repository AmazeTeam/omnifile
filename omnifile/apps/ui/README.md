# OmniFile — desktop UI

React + TypeScript + Vite + Tauri v2. See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
for the decisions behind the setup, [`docs/ENGINEERING_TASKS.md`](docs/ENGINEERING_TASKS.md)
for what's intentionally left open, [`docs/DESIGN_PRINCIPLES.md`](docs/DESIGN_PRINCIPLES.md)
for the visual/interaction rules every screen is built against, and
[`CONTRIBUTING.md`](CONTRIBUTING.md) for how approved designs relate to
implementation.

## Develop

```sh
pnpm install
pnpm dev          # web preview at http://localhost:1420
pnpm tauri dev    # native window (needs a Rust toolchain — see below)
```

## Verify

```sh
pnpm lint            # eslint
pnpm format:check    # prettier
pnpm build            # tsc -b && vite build
pnpm test            # vitest
pnpm e2e              # playwright (needs `pnpm exec playwright install` once)
```

## Native shell

`pnpm tauri dev` / `pnpm tauri build` require Rust (`rustup`) installed —
not part of this JS toolchain. `src/` and `pnpm dev`/`pnpm build` work
without it; only the native window needs the Rust side.

## One-time repo setup

Git hooks live at the repo root (this is a Python-root monorepo — see
`docs/ARCHITECTURE.md`, "Husky in a Python-root monorepo"). Run once, from
the repo root:

```sh
git config core.hooksPath .husky
```
