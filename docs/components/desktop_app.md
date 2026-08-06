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

## Library: what `GET /index/status` reports

The status payload carries four things beyond the aggregate `counts`, each
answering a question `counts` cannot:

| Field | Answers | Why `counts` can't |
|---|---|---|
| `indexedFiles` | Is there anything to search? | `counts` reads the transient jobs buffer, which housekeeping prunes — a fully-indexed corpus reports `counts={}` |
| `currentFile` / `currentStage` | What is happening right now? | `counts` gives totals per status, never which file or how far along |
| `partialFiles` | Which documents lost image content? | A document whose images failed is `done` like any other |

**`indexedFiles` is the only correct source for "is anything indexed".** The
frontend's `useLibraryStore` records folders added through this client's
Add-folder button and nothing else, so it is empty after indexing with the CLI
worker (the documented browser-mode route — no folder picker), after restoring
a database, or on a second machine. `useHasIndexedContent` ORs the backend
count with the local list so a folder mid-first-run still doesn't flash the
empty state.

**`partialFiles` exists because a completed document can be incomplete.** The
fan-in barrier releases a parent once every image reaches a terminal state,
permanently-failed included (FR-7.7) — correct for throughput, invisible to
the user. Entries are grouped by parent job and rendered as a *warning*, not
an error: the document is searchable, only its failed images' content is
missing. Provider errors are mapped to an actionable line (rate limits are the
common case) with the raw message kept in `title`.

Progress detail is published on **every** poll tick, not only at completion.
The ETA is derived from the run's own throughput and is deliberately withheld
until discovery has finished and at least three files have completed — before
that the total is still climbing and the estimate swings far enough to read as
broken.

## Library: pause, resume and pipeline tuning

`IndexingControlPanel` sits above the source list, not on a row, because the
backend runs **one** pipeline — pausing pauses all of it. It shows the live
stage and file, and appears with controls only when there is something to act
on (work in flight, or a paused engine that needs un-pausing).

| Endpoint | Effect |
|---|---|
| `POST /index/pause` | Stop admitting new work. In-flight files finish. |
| `POST /index/resume` | Start admitting again. Idempotent. |
| `GET /index/config` | Current worker counts, batch size, poll interval, and their bounds |
| `PUT /index/config` | Update them; `409` while a run is active |

**Pause is not stop.** No job state changes and the worker threads stay alive,
so resuming is instant and needs no recovery pass — see
[`indexing/engine/worker_orchestrator.md`](../indexing/engine/worker_orchestrator.md)
for the admission-gate design and its drain-safety guarantee. `paused` is
reported independently of `active`, because a just-paused run is briefly both
while its in-flight jobs finish.

**Configuration applies to the next run.** Thread counts are fixed when the
orchestrator spins up its threads, so changing them mid-run would silently do
nothing; the API returns `409` and the panel disables the fields while active
rather than pretending otherwise. Bounds are served *with* the values so the UI
never hardcodes a range that can drift from what the backend enforces. The
embedding model is shown but not settable — changing it would invalidate every
stored vector (FR-13.8).

**Known gap:** the completion branch also requires `discoveryDone`, which is an
in-process engine flag rather than database state. A backend that did not
itself start the run reports `false` indefinitely, so a source attached to a
run started elsewhere — or surviving a backend restart mid-run — stays
"indexing" until reloaded.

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

## Retrieval Evaluation page (test mode only)

The page hosts **two distinct tools**, switched with a segmented control:

* **Standard Benchmarks** — public BEIR datasets, scored automatically against
  published relevance judgments. Answers *"how does our retrieval compare?"*
* **Corpus Evaluation** — the user's own documents, with generated queries and
  their own judgments. Answers *"how well does it work on MY data?"*

Each panel owns its state and jobs; the route is only the frame. Both are
gated by the same flags as below and are Desktop-mode only.

### Corpus Evaluation

Guided sequence: **corpus → generate → review → retrieve → judge → metrics**
(`routes/corpus_eval.py` over `modules/benchmark/application/corpus_eval.py`).
It reuses the existing evaluation engine wholesale — the same entities,
metrics, JSONL stores, `EvaluationService` and exporter — adding only what a
user-supplied corpus needs. A "project" *is* a dataset id in those stores, so
queries/judgments/runs/metrics keep the existing `benchmarks/` layout.

Four design points worth knowing:

1. **Isolated index.** Selected files/folders are indexed into their own
   database (`omnifile_eval_<project>`), the same way BEIR isolates each
   dataset. Retrieval must be scoped to the corpus being measured or the
   metrics are meaningless; the Library index is also left untouched. (Search
   itself never writes — the isolation is about corpus *control*, not safety.)
   Selecting individual files works because `File_Discoverer.discover_path`
   now accepts a file as well as a directory.

2. **Queries are grounded in a source chunk.** Each generated query is written
   by the LLM *from* a specific chunk, and that chunk id is stored on the
   query. It is the one piece of near-certain ground truth available without a
   human, so it is pre-seeded as a `generated` judgment — turning the job from
   "label everything" into "confirm or correct", and giving a baseline score
   before any manual work. `Judgment.source` tracks `human` vs `generated` so
   the UI can mark unverified labels and coverage can report how much of a
   score rests on confirmed ones.

3. **One labelling pass scores every strategy.** Judgments are keyed by
   (query, chunk) and are therefore independent of *which* retriever surfaced
   a chunk. Dense, sparse and hybrid are all run and scored from the same
   judgments, and the judging queue is the deduplicated union of their
   results — a chunk found by three strategies is judged once.

4. **nDCG@k** is reported alongside Precision@k / Hit-Rate@k / MRR, using the
   graded `Label` gains (0/1/2) that the schema already carried.

Judging progress is surfaced throughout: queries judged, results judged,
confirmed-by-you vs auto-seeded, and queries with no relevant result found.

### Auto Judge

Labels every unjudged result with an LLM, as **suggestions only**. A human
label is never overwritten, every prediction stays editable, and clicking any
label rewrites it as `human` — after which it is indistinguishable from a
hand-made judgment. `JudgmentSource` therefore has three values: `human`
(authoritative), `generated` (pre-seeded from query generation) and `auto`
(Auto Judge). The UI marks the two unverified kinds distinctly and renders a
suggested label dashed, so what still needs review is visible at a glance.

Cost is the design constraint. One call per (query, result) carrying a
~32-token instruction, the query, and the passage truncated to 700 chars;
`temperature=0` and `max_tokens=5` on a **separate client** from the answering
one (whose settings belong to the user). Nothing but the label is requested, so
there are no reasoning tokens. A reply that is not exactly one of the three
labels is retried once and then left unjudged rather than guessed at — the
parser matches "Not Relevant" before "Relevant" so the two can't be confused.

**Rate limits, not model quality, are the real failure mode.** Measured on a
free Groq tier (30 RPM), six concurrent workers failed 192 of 475 calls purely
to 429s, which surfaced misleadingly as "unusable". Transient failures are now
retried with linear backoff and concurrency is capped at 3; the same run then
labelled 392. Note that the OpenAI-compatible chat API has no multi-prompt
batching, so bounded concurrency — not batching — is the throughput lever
available.

Long runs are cancellable: `POST /benchmark/cancel/{job_id}` sets a flag the
runner checks between results, so it stops cleanly and keeps everything already
committed.

**Chunk ids cross the wire as strings.** A `vector_id` is a 63-bit blake2b
hash, far beyond JavaScript's 2^53 safe-integer range. Sent as a JSON *number*
it is silently rounded by the browser, so a judgment posted back referenced a
chunk that does not exist — the label was stored against a phantom id and never
reappeared, making the judge buttons look inert. The judging payloads therefore
serialise `vector_id` as a string and the API parses it back to `int`. Any
future endpoint that round-trips a chunk id must do the same.

**Local images need three things on Tauri**, all of which must agree or an
`<img>` silently renders as alt text: `app.security.assetProtocol.enable`
(the protocol is off by default in v2), the `protocol-asset` cargo feature on
the `tauri` crate, and an `img-src` CSP that lists **both**
`https://asset.localhost` *and* `http://asset.localhost` — `convertFileSrc`
returns the `http` form on Windows/Linux and the `asset:` form on macOS, the
same platform split that previously broke CORS.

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
Configuration shows *Evaluation* (top_k, queries, docs) plus the reranker and
force-reindex toggles by default; the **extract / embed / store** worker counts
sit behind an *Advanced · pipeline workers* disclosure, because they change
indexing speed only and never affect a score — a first run should see just the
controls that alter the result. The reranker model field is progressively
disclosed only when the reranker is on. Results show headline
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
