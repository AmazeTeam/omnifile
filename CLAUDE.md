# CLAUDE.md — onboarding for AI sessions

Read this first. It is the shortest path to being useful in this repo without
re-deriving things previous sessions already worked out.

## What OmniFile is

A local-first document search and Q&A system. You point it at a folder; it
extracts text, captions the images inside those documents with a vision model,
embeds everything, and serves hybrid search plus cited answers. A React + Tauri
desktop app talks to a local FastAPI backend. There is also a **separate** cloud
backend (Google Drive) that shares `modules/` and the UI but nothing else.

## Layout, and the rule that explains it

```
omnifile/
├── apps/        entry points only — wire things up and run them
│   ├── api/         desktop FastAPI backend
│   ├── api_cloud/   cloud backend (separate DB, separate install extra)
│   ├── ui/          React + Tauri, serves both backends
│   ├── worker/      CLI indexer
│   └── scheduler/   housekeeping loop
├── modules/     all business logic, hexagonal
└── config/      every tunable, detached from implementation
```

Each module under `modules/` is `contracts/` (ports) · `domain/` (pure logic) ·
`application/` (orchestration + `factory.py`, the composition root) ·
`infrastructure/` (adapters). **Dependencies point inward.** `domain/` imports no
adapter; `contracts/` names no concrete technology. When adding something, find
the layer first — most review comments on this repo are "this belongs one layer
in."

`apps/` never contains business logic. If a route is doing more than
validate → call a service → shape a response, it is in the wrong place.

## Non-obvious facts that have cost time

- **Everything is PostgreSQL.** Permanent stores *and* the transient pipeline
  buffers, in one database. Some older docs say the buffers are SQLite; they are
  not, and haven't been for a while. Likewise, some docs say FAISS — the vector
  store is pgvector (`PgVectorStore`, table `vectors`).
- **The schema is created on connect**, by `modules/shared/postgres_init.py` and
  `buffers_init.py`, with `CREATE TABLE IF NOT EXISTS`. That cannot *add a
  column* to an existing table — a schema change to a buffer table means the old
  table silently survives and rows fail to insert. This caused a real "indexes 0
  vectors" bug; the fix was dropping the buffer tables on reset.
- **PostgreSQL text columns reject NUL (`0x00`) bytes.** Extracted text from real
  PDFs contains them. `extraction_orchestrator.py` strips them at the extraction
  boundary. Symptom if reintroduced: `psycopg` "pipeline aborted" spam and
  silently failing documents.
- **`chunk_vector_id` is a 63-bit blake2b hash** — larger than JavaScript's
  `Number.MAX_SAFE_INTEGER`. Any id crossing the API boundary must be a
  **string**, or the frontend silently rounds it. Judging buttons once appeared
  to do nothing for exactly this reason.
- **`job_id` is an opaque `uuid4`, not derivable from a file at all.** It used
  to be a hash of content+size+mtime, which meant every real edit minted a new
  `job_id` and the previous version's metadata/chunks/vectors were never
  cleaned up — permanent duplicates on every edit, and a rename was invisible
  since the stale row's `path` just sat there forever. If you find code (or a
  doc) that recomputes `job_id` from a path or file content to look something
  up, that code predates the fix and is wrong — use
  `MetadataDB.get_by_path`/`get_by_job_id` instead. See
  `docs/indexing/pipeline/1.discovery.md` for the current identity/change-
  detection mechanism.
- **Per-page re-indexing skips unchanged pages, but by page number, not page
  identity.** `ExtractionWorker` compares each page's freshly chunked
  content hash against `pages` (`MetadataDB.get_page_hashes`) and only
  clears/re-embeds/re-analyzes pages that actually changed;
  `chunk_index`/`image_index` continue upward from the current max
  (`ChunkStore.get_max_chunk_index`, `IImageJobQueue.get_max_image_index`)
  rather than being reused or derived from the page number, so a cleared
  page's freed slots can never collide with an untouched page's rows. The
  gap: matching is by page **number**, so inserting/deleting a page shifts
  every later page's number and makes it look changed (safe, just not
  optimal — same-page-count edits are the case this actually optimizes).
  Non-paginated formats (DOCX/TXT/CSV/MD) and standalone image files still
  get a whole-job clear on re-index, since there's no page to scope by. See
  `docs/CHANGELOG.md`, "Per-page incremental re-indexing."
- **Re-indexing a changed file re-analyzes EVERY image, not just changed
  ones.** `extracted_images` rows are keyed by `(job_id, image_index)` and
  the insert is `ON CONFLICT DO NOTHING` — if a re-index doesn't clear them
  first, an image at an unchanged index silently never gets re-queued for
  VLM analysis, even though its chunks were just deleted. Fixed by clearing
  `extracted_images` alongside chunks/vectors in `_reindex_existing`
  (`discovery_producer.py`) — but that only makes it *correct*, not
  incremental. A 200-image document with one sentence of text edited still
  re-sends all 200 images to the VLM.
- **`load_local_env()` uses `override=True`.** `.env` beats exported environment
  variables. Deliberate, but it inverts the usual expectation. Bites in
  practice when trying to point a test run at a scratch database: `conftest.py`
  calls `load_local_env()` at collection time, so `METADATA_DATABASE_URL`
  exported before `pytest` runs gets silently overwritten by `.env`'s value —
  pointing at a scratch DB requires editing `.env` itself, not exporting.
- **Ollama (LLM/VLM/embedding) shares one `ollama_base_url`, not three.**
  `GenerationConfig`/`ImageAnalysisConfig`/`EmbeddingConfig` each have their
  own `for_ollama()` preset, but the `app_settings` table and Settings UI
  store/expose a single base URL for all three, since in practice they all
  point at the same local server. Changing the embedding model is the one
  role with a real guard: `/settings/embedding` refuses the change (409)
  unless `metadata_db.count_files() == 0`, since it invalidates every
  existing vector (pgvector's column width is fixed at creation). A VLM
  change persists but does **not** rebuild the already-running
  `TextIndexingEngine` — that's built once at process start
  (`apps/api/main.py`) and reused for the process's lifetime, so it takes
  effect on the *next* backend start, not live. See `docs/CHANGELOG.md`,
  "Ollama as a fully offline, user-selectable local runtime."
- **"Is anything indexed?" has exactly one correct source: `indexedFiles` on
  `GET /index/status`,** which counts the permanent `metadata` table. Not
  `counts` — that reads the transient jobs buffer, which housekeeping prunes,
  so a fully-indexed corpus reports `counts={}`. And not the frontend's
  `sources` list, which only records folders added through *this client's*
  Add-folder button; an index built by the CLI worker or restored from a dump
  leaves it empty. Search/Ask/Library each got this wrong and told users with
  a populated index that it was empty.
- **A document can be `done` and still be missing content.** The fan-in
  barrier releases a parent once every image reaches a terminal state,
  including permanently failed — so a document whose diagrams all failed VLM
  analysis is indistinguishable from a complete one unless you check
  `partialFiles`. Rate limits make this common, not theoretical: one sample
  run finished with a document at 3 of 30 images indexed.
- **Pause is admission control, not shutdown.** `AdmissionGate`
  (`text_indexing/application/admission.py`) is asked before every claim, so a
  `run_once()` already underway always finishes — pausing can never strand a
  job in a `*-ing` state. One gate instance is shared by the engine, the
  orchestrator and the discovery producer; building one per collaborator makes
  `pause()` close a gate nothing reads. This is the seam a real scheduler
  replaces, which is why worker counts and ordering belong behind it rather
  than in a flag on the engine.
- **Anything on `/index/status` runs on a polled endpoint.** It is fetched
  every couple of seconds by two hooks, against a shared pool of **10**
  connections. A per-job lookup added there is an N+1 that exhausts the pool
  and takes the whole backend down with `PoolTimeout` — which already happened
  once. Aggregate instead (`IJobQueue.get_many`,
  `IImageJobQueue.counts_by_job`).
- **`discoveryDone` is an in-process engine flag, not database state.** A
  backend that did not itself start the run reports `false` forever, so the
  UI's completion branch never fires and a source shows "indexing" until
  reloaded. Known, unfixed.
- **Vite reads env only from `omnifile/apps/ui/`,** never the repo root. The two
  benchmark flags therefore live in two different files (see below).
- **`pnpm dev` has no native folder picker.** Anything touching
  `platform/tauri.ts`, the asset protocol, notifications, or dialogs must be
  tested with `pnpm tauri dev`.
- **Tauri's webview origin is platform-dependent** (`http://tauri.localhost` on
  Windows/Linux, `tauri://localhost` on macOS), as is `convertFileSrc`
  (`http://asset.localhost` vs `asset:`). Both forms are needed in CORS and CSP;
  omitting one produces a bare "Failed to fetch" that points nowhere near CORS.
- **Integration tests are not isolated from pre-existing rows.** They pass on a
  clean database and fail against one a live backend has used. That looks exactly
  like a regression and isn't. `docs/DEVELOPMENT_WORKFLOW.md` has the truncate
  snippet.
- Two tests in `tests/integration/test_retrieval.py` fail on a clean database
  today (`test_dense_on_empty_index_returns_empty`,
  `test_hybrid_finds_rare_token_that_dense_alone_ranks_poorly`). Pre-existing,
  unrelated to recent work — don't attribute them to your change without
  checking.

## Recent design decisions

**Docker (2026-08).** Only PostgreSQL — and optionally Ollama and Adminer,
behind compose profiles — run in containers. The API and desktop app stay
**native**, because indexing takes an arbitrary host path from the OS file
picker; containerising it would mean one fixed bind-mounted documents root plus
host↔container path translation for indexing, "reveal in folder", and image
thumbnails. That is a product decision, not a packaging one. This required
**zero code changes**. `docs/DOCKER.md` records the reasoning, the
already-have-Postgres-on-5432 conflict, and a checklist if the API ever is
containerised.

**Image indexing.** One VLM call per image yields a caption plus OCR text, which
is then indexed as ordinary text — so images are searchable through the same
retrieval path, with no separate image index. A fan-in barrier
(`ANALYZING_IMAGES`) holds the job until every image is done, and chunks are
keyed `(job_id, image_index, chunk_index)` so a document's own text and its
images' text can't collide. See `docs/image_indexing.md`.

**Retrieval evaluation (2026-08).** Two tools, one page, both test-mode only:
BEIR standard benchmarks (public relevance judgments → automatic scoring) and
Corpus Evaluation (your own documents → LLM-generated queries, human judgments,
plus an LLM **Auto Judge** whose labels are always suggestions and always
editable). Metrics are nDCG@k, P@k, Hit Rate@k, MRR. Only `human` judgments are
authoritative. `benchmarks/README.md` is the reference.

**Stable file identity (2026-08).** `job_id` changed from a content-derived
hash to an opaque surrogate key (`uuid4`), minted once and never recomputed —
the earlier scheme silently duplicated a file's index entry on every real
edit and couldn't detect a rename at all. Discovery now runs a cost-ordered
funnel per file (unchanged → touched-but-identical → really changed → new-
or-renamed), re-indexes a changed file under its *existing* `job_id` after
clearing its old chunks/vectors, and detects a rename via content-hash
matching against paths that vanished from the same scan (reusing
`MetadataDB.update_path`, not a new mechanism). Per-page PDF hashing ships as
data collection only — see the note above. Debounce defaults **off**: this
pipeline is a one-shot scan, not a live watcher, so a nonzero default only
made "save, then click Sync" feel broken. See
`docs/indexing/pipeline/1.discovery.md` and `docs/CHANGELOG.md`.

## Working in the repo

Setup, running, and troubleshooting: [`README.md`](README.md).
Day-to-day development, testing conventions, git and docs policy:
[`docs/DEVELOPMENT_WORKFLOW.md`](docs/DEVELOPMENT_WORKFLOW.md).

```bash
docker compose up -d --wait                                    # database
python -m uvicorn omnifile.apps.api.main:app --port 8000       # backend
cd omnifile/apps/ui && pnpm tauri dev                          # desktop app
pytest                                                          # 242 tests
cd omnifile/apps/ui && pnpm build && pnpm lint && pnpm test    # before any UI change
```

Evaluation tooling needs **both** flags: `OMNIFILE_ENABLE_BENCHMARK=1` in the
repo-root `.env` (backend routes; read at import time) and
`VITE_ENABLE_BENCHMARK=1` in `omnifile/apps/ui/.env` (frontend; tree-shaken out
otherwise). `pnpm dev:test` / `pnpm tauri:test` set the second for you.

Verify backend isolation after touching either backend — this must print
`False`:

```bash
python -c "import omnifile.apps.api.main as m; import sys; print('api_cloud loaded:', any('api_cloud' in mod for mod in sys.modules))"
```

## Conventions

- **Comments explain *why*, never *what*.** This codebase's comments carry the
  reasoning and the rejected alternative — match that density and voice rather
  than narrating the line below.
- `docs/CHANGELOG.md` entries follow **symptom → root cause → fix →
  verification**. Write them that way.
- Fix by root cause. Several bugs here were first "fixed" at the symptom and
  came back; the entries in the changelog say so.
- Don't push, merge, rebase, or touch remote state unless explicitly asked.
- Prefer updating the existing doc on a topic over adding a dated snapshot.

## Where to read next

| Question | File |
|---|---|
| What changed and why | `docs/CHANGELOG.md` |
| System design and decisions | `docs/1.SYSTEM.md`, `docs/2.DECISIONS.md`, `docs/3.COMPONENTS.md` |
| How indexing works | `docs/indexing_mechanism.md`, then `docs/indexing/` |
| How search works | `docs/retrieval.md` (`retrieval_design.md` is a historical draft) |
| Multi-turn memory / multi-chat (Ask) | `docs/conversations.md` |
| Frontend | `docs/UI_ARCHITECTURE.md`, `omnifile/apps/ui/CLAUDE.md` |
| Evaluation | `benchmarks/README.md` |
| Docker | `docs/DOCKER.md` |
| Cloud | `omnifile/apps/api_cloud/HANDOFF.md`, `docs/DESKTOP_CLOUD_INTEGRATION.md` |
| Security — start here | `docs/security/HANDOFF.md`, then the per-area docs in `docs/security/` |
