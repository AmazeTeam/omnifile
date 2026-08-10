/**
 * Build-time feature flag for the (test-only) prompt-injection demo toggle.
 *
 * Mirrors lib/benchmark.ts exactly, for the same reason: set
 * VITE_ENABLE_INJECTION_DEMO=1 (via `pnpm dev:test` / `pnpm tauri:test`, which
 * run Vite in the `benchmark` mode that loads `.env.benchmark`). In a normal
 * `pnpm dev` / `pnpm tauri dev` / production build the var is undefined, so
 * this is `false`, the Settings control is omitted, and its code is tree-shaken
 * out of the bundle entirely.
 *
 * Why a build-time flag rather than a plain setting: this toggle turns OFF a
 * security defence. A runtime-only switch could be left off after a demo, or
 * shipped in a state nobody checked. Compiling it out of real builds means the
 * vulnerable path is not merely discouraged in production -- it is absent.
 *
 * The server-side half of the gate is OMNIFILE_ENABLE_INJECTION_DEMO in
 * apps/api, which ignores the field outright when unset. Both halves are
 * required: this one hides the control, that one refuses the change.
 */
export const INJECTION_DEMO_ENABLED =
  import.meta.env.VITE_ENABLE_INJECTION_DEMO === "1";
