/**
 * Build-time feature flag for the (test-only) BEIR Benchmark page.
 *
 * Set VITE_ENABLE_BENCHMARK=1 (via `pnpm dev:test` / `pnpm tauri:test`, which
 * run Vite in the `benchmark` mode that loads `.env.benchmark`). In a normal
 * `pnpm dev` / `pnpm tauri dev` / production build the var is undefined, so this
 * is `false`, the nav item and route are omitted, and the benchmark code is
 * tree-shaken out of the bundle entirely.
 *
 * The server-side half of this gate is OMNIFILE_ENABLE_BENCHMARK in apps/api.
 */
export const BENCHMARK_ENABLED = import.meta.env.VITE_ENABLE_BENCHMARK === "1";
