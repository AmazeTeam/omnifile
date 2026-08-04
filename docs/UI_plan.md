# OmniFile Testing UI — Execution Plan

> **Historical.** This planned the *Streamlit* testing console (`e2e/app.py`),
> which was built and still runs, but the product UI is now the React + Tauri
> desktop app (`omnifile/apps/ui`) and evaluation lives in its Retrieval
> Evaluation page. Details here are stale in two ways worth flagging: the vector
> store is PostgreSQL + pgvector, not FAISS on disk (so the "single-writer"
> ground rule no longer applies), and `data/beir/<dataset>/` now holds only
> `manifest.json`. Kept for the reasoning; see
> [`../benchmarks/README.md`](../benchmarks/README.md) for what exists today.

**For the next coding session: read this top-to-bottom, then execute Workstreams 1→5 in order.**
Goal: run *everything* from the Streamlit UI (no terminal) — folder indexing, LLM answering, and
the BEIR benchmark — reusing the existing factories. This is a testing/demo tool.

Run the app with: `pip install -e ".[dev,demo,eval]"` then `streamlit run e2e/app.py`.

---

## 0. Ground rules (read first — these prevent the real bugs)

1. **Two separate data "worlds" — never mix them:**
   | | PRODUCT world | BENCHMARK world |
   |---|---|---|
   | Data | the folder the user scans | BEIR datasets |
   | Store | main DB (`METADATA_DATABASE_URL`) + `data/faiss` | per-dataset DB `omnifile_beir_<x>` + `data/beir/<x>/faiss` |
   | Actions | index → search → **LLM answer** | index → **score only (NO LLM)** |
   The **Ask page answers only from the PRODUCT store.** The Benchmark page is evaluation-only and
   must never feed the LLM. Keep them on separate pages with separate component builders.

2. **FAISS is single-writer.** Never run two indexers against the same FAISS dir. Guard the UI so
   only **one index runs at a time** (a shared `is_indexing` flag).

3. **Streamlit reruns the script on every interaction; background threads must not touch `st.*` or
   `st.session_state`.** Long work (indexing) runs on a background thread that writes to a
   **module-level** state object + log buffer; the UI polls it. The current `e2e/app.py` already
   does this for folder indexing — lift that pattern into a shared runner.

4. **After ANY index, call `service.refresh()`** or new docs are invisible to BM25 (sparse).

5. **Long index in a browser is fragile** — closing the tab can kill the daemon thread. Show a
   warning; keep the CLI (`scripts/eval_beir.py`) as the robust path for full-corpus indexes. Do
   **not** delete the CLI.

6. Env: `GROQ_API_KEY` is in `.env` (already added). `load_local_env()` loads it.

---

## 1. Existing APIs to reuse (do NOT reinvent)

- **Indexing:** `build_text_indexing_engine(config, *, embedder=, metadata_db=, chunk_store=, vector_store=)`
  → engine with `.start(path, recursive)`, `.status()`, `.stop()`, `.run_blocking()`.
  `status()` → `{counts: {status: n}, enqueued, discovery_done, active}`. Terminal statuses:
  `done`/`failed`. Use `start()` + poll `status()` (not `run_blocking`) when you need a progress bar.
- **Search:** `build_search_service(worker_config, retrieval_config, *, embedder=, chunk_store=, vector_store=)`
  → `HybridSearchService.search(Query(text, top_k, strategy)) -> list[SearchResult]`; `.refresh()`.
- **Answer:** `build_answer_service(worker_config, generation_config, *, search_service=, llm_client=, metadata_db=)`
  → `AnswerService.answer(q, top_k) -> Answer`; `.stream(q, top_k) -> StreamedAnswer`
  (iterate it for `Delta`s, then read `.answer` for the final `Answer` with citations).
- **GenerationConfig** (`omnifile/config/generation.py`): `base_url`, `model`, `api_key` (from
  `GROQ_API_KEY`), `max_tokens`, `temperature`, `stream`, `max_context_tokens`; `.for_ollama()`.
- **Schemas** (`omnifile/modules/shared/schemas.py`): `Query`, `SearchStrategy`, `SearchResult`,
  `Answer` (`.text`, `.citations`, `.finish_reason`), `Citation` (`marker`, `job_id`, `path`,
  `page_number`, `section_title`).
- **Benchmark core** — currently in `scripts/eval_beir.py`: `load_beir`, `select_docs`, `materialise`,
  `evaluate(service, job_to_doc, queries, qrels, judged, strategy, top_k, scorable) -> dict`,
  `ensure_dataset_db(base_url, dataset) -> url`, `_dataset_dir`, `_manifest_path`, `DATASETS`,
  `index_one`, `score_one` (these take argparse `args` + print — to be extracted in WS1).
- **Existing UI** (`e2e/app.py`): `get_components`, `get_search_service`, `run_indexing` (has the
  background-thread + progress + `_LOG_BUFFER` pattern), `document_path`, `index_stats`, an
  OS-open-file helper. Reuse these; don't rewrite from scratch.

---

## 2. Workstream 1 — Extract benchmark logic from the CLI

`scripts/` is not an importable package, and the current benchmark code prints to stdout. Extract a
reusable, UI-friendly core.

1. **Create `omnifile/modules/benchmark/service.py`.** Move in: `load_beir`, `select_docs`,
   `materialise`, `evaluate`, `ensure_dataset_db`, dataset-path helpers, `DATASETS`, manifest
   read/write, the id-coercion `str()` fix, the per-dataset DB derivation, and the `--force` guard
   logic. Add these UI-facing functions:
   - `list_datasets() -> list[dict]` — each `{name, docs, note, indexed: bool, indexed_at, n_docs,
     embedding_model}` (reads the manifest if present).
   - `is_indexed(dataset) -> bool`; `read_manifest(dataset) -> dict | None`.
   - `index_dataset(dataset, *, base_url, embedder, docs=0, force=False,
     extract_workers=1, embed_workers=1, store_workers=1, progress_cb=None) -> dict`
     — materialise corpus to a temp dir, index into the persistent per-dataset DB + FAISS, write the
     manifest. **Use `engine.start()` + poll `status()`** so `progress_cb(done, total, docs_per_sec)`
     can be called during the run; `stop()` at the end. Honor the `force` guard (refuse if
     `is_indexed` and not `force`).
   - `score_dataset(dataset, *, base_url, embedder, queries=50, top_k=10) -> dict`
     — read-only: load manifest, build the search service over the persisted store, rebuild
     `job_to_doc` from the per-dataset DB + manifest, run `evaluate` for dense/sparse/hybrid, return
     `{reports, queries, docs}`. Raise a clear error if not indexed.
2. **Rewrite `scripts/eval_beir.py` as a THIN CLI** over `benchmark.service` (import + call, keep
   argparse + printing). Preserve the `index`/`score`/`run`/`list` subcommands. Verify parity:
   `python scripts/eval_beir.py score --dataset scifact` still works.
3. **Add `tests/unit/test_benchmark_service.py`** — cover `is_indexed`/`read_manifest`/`list_datasets`
   against a temp manifest (no network, no DB). `index_dataset`/`score_dataset` stay integration-only.

---

## 3. Workstream 2 — Multipage shell + shared components

1. **Restructure `e2e/app.py` into a multipage app** (`st.navigation` / `st.Page`; streamlit 1.59
   supports it). Pages: **Search · Ask · Benchmark · Settings.**
   - `e2e/app.py` = entry: `load_local_env()`, build the nav, shared header/footer.
   - `e2e/lib/components.py`: cached (`@st.cache_resource`) builders — `get_product_components()`
     (embedder, metadata_db, chunk_store, vector_store, WorkerConfig), `get_search_service()`,
     `get_answer_service()` (uses current Settings → GenerationConfig), `index_stats()`.
   - `e2e/lib/runners.py`: the background-index run manager (thread + module-level progress state +
     log buffer), lifted from the current `run_indexing`; a single shared `is_indexing` guard used
     by both Search and Benchmark pages.
   - `e2e/pages/1_Search.py`, `2_Ask.py`, `3_Benchmark.py`, `4_Settings.py`.
2. **Move the existing folder-index + search UI into `1_Search.py`**, using the shared components.
   After an index completes, call `search_service.refresh()`. Guard: block starting an index while
   `is_indexing`.
3. **`4_Settings.py`** (or a sidebar): provider (**Groq default** / Ollama), model, temperature,
   max_tokens, default top_k, default strategy. Show `LLM: Groq — key loaded ✓/✗`. Persist in
   `st.session_state`; feed into `GenerationConfig`.

---

## 4. Workstream 3 — Ask (LLM) page (`2_Ask.py`) — PRODUCT world only

- Inputs: question, strategy (dense/sparse/hybrid), top_k slider.
- Build the answer service via `get_answer_service()` (over the **folder-indexed PRODUCT store**).
- **Stream:** `st.write_stream` over `AnswerService.stream(q, top_k)` deltas; then read
  `streamed.answer` for the final `Answer`.
- **Render:** the answer text (keeps `[n]` markers), then a **Sources** list — each `Citation`
  (file path, page, section) with an "open file" button (reuse `document_path` + OS-open). Add an
  expander **"Retrieved passages"** showing the `SearchResult`s that fed the answer (text, score,
  which retriever matched) — this transparency is the point of a testing tool.
- **Refusal:** if `answer.finish_reason == "no_context"`, show the "I don't know" text plainly.
- **Errors:** catch LLM/API errors → `st.error` (no traceback). If `GROQ_API_KEY` missing, show a
  hint pointing at Settings.
- **Guard:** disable Ask while `is_indexing` (stores may be mid-write).

---

## 5. Workstream 4 — Benchmark page (`3_Benchmark.py`) — evaluation-only, NEVER the LLM

- **Dataset table:** for each in `DATASETS` (+ a custom-name box), show name / ~docs / indexed?
  (✓ + `indexed_at` + `n_docs` + embedding model from manifest) / actions.
- **Per-row actions:** Index (if not indexed) · Re-index (force, with a confirm) · Score.
- **Combined scoring:** multi-select datasets → "Score selected" runs `score_dataset` for each
  indexed one → per-dataset tables + **mean nDCG@10**.
- **Index flow:** show an ETA (`DATASETS[x].docs * 0.3s / embed_workers`), a **progress bar + live
  docs/sec** via `progress_cb` (background thread + polling, same runner as Search), and a **warning
  that closing the tab interrupts**. Worker counts configurable (defaults: extract 2, embed 4–8,
  store 1).
- **Score flow:** queries slider (0 = all), top_k (default 10). Read-only, seconds. Show a results
  table + a **bar chart** (dense/sparse/hybrid per nDCG@10 / Recall / MRR). Print the subset caveats
  (`--docs` breaks comparability; `--queries` is an unbiased sample).
- **Guards + notes:** one index at a time (`is_indexing`); Score disabled until indexed; note "first
  index of a dataset downloads it from HuggingFace"; a visible reminder "Benchmark data is separate
  from your folder index — the Ask page does not use it."

---

## 6. Workstream 5 — Deps & verification

- **Deps:** confirm extras in `pyproject.toml` — `demo=["streamlit"]`, `eval=["datasets"]`;
  `openai` is already a runtime dep. Install with `pip install -e ".[dev,demo,eval]"`.
- **Verify (the builder runs these; the user needs none of it):**
  1. `streamlit run e2e/app.py` boots headless (HTTP 200, no errors) — use the headless-launch +
     `Invoke-WebRequest` pattern already used in this repo's history.
  2. **Search page:** index `demo_docs/` → progress bar advances → search returns hits.
  3. **Ask page:** with `GROQ_API_KEY` set, ask a question → answer streams with citations + the
     retrieved-passages expander; unset the key → clean `st.error`, no traceback.
  4. **Benchmark page:** Index `scifact` with `--docs 400` (small) via the UI → progress → manifest
     written; Score → **non-zero** table + chart; reload → shows "indexed", Score works **without
     re-indexing**; Re-index requires the force confirm.
  5. `pytest tests/unit tests/integration -q` still green (add the WS1 benchmark-service unit test).
  6. `python scripts/eval_beir.py score --dataset scifact` still works (CLI parity after extraction).

---

## 7. Suggested file layout (target end state)

```
e2e/
  app.py                     # st.navigation entry
  lib/
    components.py            # cached resource builders (product world)
    runners.py              # background index thread + progress state + log buffer + is_indexing
  pages/
    1_Search.py             # folder index + hybrid search (PRODUCT)
    2_Ask.py                # LLM answers over the indexed folder (PRODUCT)
    3_Benchmark.py          # BEIR index/score/results (BENCHMARK, no LLM)
    4_Settings.py           # provider/model/params + LLM status
omnifile/modules/benchmark/
  service.py                # extracted, importable, progress callbacks (WS1)
scripts/eval_beir.py        # thin CLI over benchmark.service (kept)
tests/unit/test_benchmark_service.py
```

---

## 8. The gaps this plan explicitly closes (from review)

1. Two-worlds separation (PRODUCT vs BENCHMARK stores) — §0.1, separate pages/builders.
2. Benchmark logic extracted from the CLI so the UI can call it + show progress — WS1.
3. Long-run browser fragility — warning + keep CLI (§0.5).
4. FAISS single-writer — one-index-at-a-time guard (§0.2).
5. BM25 staleness — `refresh()` after every index (§0.4).
6. LLM config/error surface — Settings page + `st.error` handling (WS3, §3.3).
7. Answer transparency — retrieved-passages expander on the Ask page (WS3).

---

## 9. Amendments (added after reading the actual code)

**A. Navigation — do NOT use `st.navigation`/`pages/`.** The existing app documents that the native
sidebar does not render in this Streamlit build (comment near `main_col, rail_col`), and Streamlit's
native multipage (`pages/` dir) puts nav in that sidebar. Instead: a **top horizontal `st.radio`**
page switcher in `e2e/app.py` that dispatches to render functions in **`e2e/views/`** (Search · Ask
· Benchmark · Settings). Reliable, matches the app's working approach, still "separate pages".

**B. Progress is INLINE polling, not a background thread.** `run_indexing` already polls
`engine.status()` in the main run and updates `st.progress` live (it blocks the rerun; the tab must
stay open). Reuse this exact pattern for the benchmark index. Because it's one thread, `progress_cb`
can safely touch `st.*`. (The `_LOG_BUFFER` exists for the engine's own worker-thread logs, which is
still needed.) Supersedes the "background thread" wording in §0.3 / WS4.

**C. `benchmark.service.index_dataset(..., progress_cb=None)`** uses `engine.start()` + a
`status()` poll loop (like `run_indexing`), calling `progress_cb(done, total, docs_per_sec)` each
tick, then `engine.stop()`. CLI passes a printing callback; UI passes a `st.progress` updater.

**D. Settings page — full config surface (`e2e/views/settings.py`):**
- Provider: **Groq** (default) / **Ollama** radio. Groq → model dropdown
  (`llama-3.3-70b-versatile` default, `llama-3.1-8b-instant`, `openai/gpt-oss-120b`, + free-text).
  Ollama → `base_url` (default `http://localhost:11434/v1`) + model text field.
- Generation params: `temperature`, `max_tokens`, `max_context_tokens` (advanced expander).
- Shared retrieval defaults: default `top_k`, default strategy (used by Search + Ask).
- **"Test LLM connection" button** — sends a 1-token trivial prompt via the built `LLMClient`,
  reports ✅ latency or the error message. Critical QoL for "I added the key" — verify before Ask.
- All settings live in `st.session_state`; `get_answer_service()` reads them to build
  `GenerationConfig`. Changing provider/model clears the cached answer service.

**E. `.env.example` — document the LLM key.** Add `GROQ_API_KEY=` (and a commented
`# OLLAMA_BASE_URL=http://localhost:11434/v1`) so it's discoverable.

**F. Search page QoL:** expose folder-index worker counts (extract/embed/store, defaults 2/4/1) +
an ETA; keep the last folder path (already done). Add a guarded **"Clear main index"** button
(drops `metadata`/`chunks` in the main DB + `vector_store.clear()`+`save()`) for fresh testing.

**G. Ask page QoL:** show token usage (`answer.prompt_tokens`/`completion_tokens`); keep a simple
in-session Q&A history (list of past question+answer); empty-state guidance ("index a folder first")
when the main store is empty.

**H. Benchmark page QoL:** persist the last score results in `st.session_state` so they survive
reruns / page switches; a **download button** (results as JSON); per-dataset worker counts + ETA;
show the manifest's `indexed_at` / `n_docs` / `embedding_model`.

**I. Global status strip** (top of every page): DB reachable ✓/✗, embedding model, main-store
docs/chunks/vectors, and `LLM: <provider> — key ✓/✗`. Built from `index_stats()` + settings.

**J. Model-consistency note:** the benchmark scores with the embedding model recorded in each
dataset's manifest; the product store uses `WorkerConfig().embedding_model_name`. They are the same
default today — if a user ever changes the product embedding model, the benchmark stores are
independent and unaffected (separate FAISS + DB), which is correct. No action needed; just don't
"fix" it by sharing stores.

**Corrected file layout:**
```
e2e/
  app.py                     # top-radio nav + global status strip + dispatch
  lib/
    components.py            # cached builders: product components, search svc, answer svc, stats
    indexing.py             # run_folder_index() (inline-polling, lifted from run_indexing)
    styling.py              # CSS + metric_card/mode_pill helpers
    osutil.py               # open_path / document_path
  views/
    search.py               # render(ctx)  — folder index + hybrid search (PRODUCT)
    ask.py                  # render(ctx)  — LLM answers over the folder (PRODUCT)
    benchmark.py            # render(ctx)  — BEIR index/score/results (no LLM)
    settings.py             # render(ctx)  — provider/model/params + Test connection
omnifile/modules/benchmark/service.py    # extracted core + progress_cb (WS1)
scripts/eval_beir.py                     # thin CLI over benchmark.service
tests/unit/test_benchmark_service.py
```
