# DESKTOP APPLICATION

## Purpose

The Desktop Application provides the primary user interface for interacting with OmniFile. It enables users to configure the system, manage indexing operations, search indexed knowledge, and access agentic capabilities.

---

## Responsibilities

The component is responsible for:

* Managing data sources and indexing configurations. e.g. Which file types / folders to index
* Initiating and monitoring indexing operations.
* Providing search and retrieval interfaces.
* Providing access to agentic functionality.
* Displaying system status, progress, and results.
* Managing user preferences and application settings.

---

## Interfaces

**Input**

* User interactions.

**Output**

* Requests to the API component.
* Visualization of system state and operation results.

---

## Constraints

* The component contains no business logic.
* All system interactions occur through the API component.
* The user interface is independent of the underlying implementation of OmniFile.

---

## Interface scale (zoom)

The interface can be scaled with the standard desktop shortcuts —
`Ctrl/Cmd +`, `Ctrl/Cmd -`, `Ctrl/Cmd 0` — or from **Settings → General →
Interface scale**. The level is a discrete ladder (`ZOOM_LEVELS` in
`state/ui-store.ts`, 75%–150%) so the shortcuts land on predictable sizes, and
it is persisted with the other durable UI preferences, so it survives a
relaunch.

Implemented in `lib/hooks/use-zoom.ts` (mounted once in `AppShell`) by scaling
the **root font size**. Tailwind sizing and spacing are rem-based, so type,
padding and controls scale together — while viewport units keep resolving
against the real window. The CSS `zoom` property was rejected for this: it also
scales `h-svh`, making the shell taller than the window and adding an outer
scrollbar at any level above 100%.

---

## Completion notifications

Long-running, walk-away work — folder indexing and benchmark index/score/batch
runs — reports completion through `lib/notifications.ts`
(`notifyTaskComplete`), on two deliberately non-redundant channels:

* An **in-app toast** always fires. It needs no permission, works in the
  browser build, and is the right feedback when the user is looking at the app.
* An **OS notification** fires *only* when the window is hidden or unfocused,
  so a foreground run doesn't get announced twice.

Delivery goes through the platform boundary (`PlatformAdapter.notify`, with a
`canNotify` capability), so feature code never imports a notification API
directly. The Tauri adapter uses `tauri-plugin-notification` (registered in
`src-tauri/src/lib.rs`, permission `notification:default` in
`capabilities/default.json`) and requests OS permission lazily — on the first
notification worth sending, not at startup. The web adapter uses the browser
`Notification` API. `notify()` never throws: it resolves `false` when a
notification can't be shown, because a blocked notification must not surface as
a failure in the task that triggered it — the toast has already informed the
user.

---

## Benchmark page (test mode only)

A **BEIR retrieval benchmark** page is available in the desktop app for evaluation
purposes. It is a developer/QA tool, not a user-facing feature, and is **hidden
from normal builds**.

**Gating (two independent flags, both required):**

* Frontend — `VITE_ENABLE_BENCHMARK=1`, set by the `benchmark` Vite mode
  (`.env.benchmark`). Run it with `pnpm dev:test` (browser) or `pnpm tauri:test`
  (desktop window). A normal `pnpm dev` / `pnpm tauri dev` / production build has
  the flag unset, so the nav item and route are absent **and the benchmark code
  is tree-shaken out of the bundle entirely**. Also gated to **Desktop mode**
  (never Cloud).
* Backend — `OMNIFILE_ENABLE_BENCHMARK=1` on `apps/api`. The `/benchmark/*`
  endpoints (`routes/benchmark.py`) are registered only when this is set, so a
  normal backend never exposes them.

**What it does.** One page (no sub-tabs), laid out as a numbered workflow —
**① Dataset → ② Configuration → ③ Run → ④ Progress → ⑤ Results**. Datasets are
selectable cards showing indexed state, corpus size and their isolated database.
Configuration is split into *Evaluation* (top_k, queries, docs) and *Pipeline
workers* (**extract / embed / store** — every worker count the indexing pipeline
accepts), plus reranker and force-reindex toggles; the reranker model field is
progressively disclosed only when the reranker is on. Results show headline
metrics, the full per-strategy table (nDCG/Recall/Precision/Hit-Rate/MRR +
latency), run provenance (embedding model, chunk config, hybrid weights, git
commit, timestamp), and JSON/CSV export.

**Progress reporting.** Both index and score spend most of their wall-clock time
*before* any countable unit exists — downloading the BEIR corpus, and building
the BM25 index over every stored chunk. Reporting only countable progress left
the bar frozen at 0% for the entire visible run, then jumping to 100%. The
service therefore emits a `phase_cb` alongside `progress_cb`
(`downloading` → `preparing` → `indexing`, and `downloading` →
`building retriever` → `scoring`), the API tracks `phase_started_at` so the ETA
is computed from the current phase's own rate (not whole-job elapsed, which
over-estimates and is meaningless in a batch where the counter resets per
dataset), and the status exposes `indeterminate` so the UI shows a pulsing bar
for uncountable phases instead of a misleading 0%. `batch_run` forwards both a
score progress callback and the phase callback, so progress keeps moving across
every dataset in a batch. The UI renders this as a phase timeline plus
progress / documents-or-queries / elapsed / throughput-or-ETA readouts.

**Isolation.** Long operations run as a background job on the API (polled via
`GET /benchmark/status/{job_id}`; one job at a time, 409 while busy). All
benchmark data is fully isolated: each dataset indexes into its **own** database
(`omnifile_beir_<name>`) and `data/beir/<name>/` — the product database is never
touched. The UI surfaces the active benchmark database vs. the product database
so this isolation is visible.

The page holds no benchmark logic; it wraps `omnifile.modules.benchmark.service`
(the same BEIR index/score/batch code used by the CLI and the Streamlit console)
through the API. See `docs/retrieval.md` for the benchmark itself.
