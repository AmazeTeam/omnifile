# Retrieval Evaluation (as built)

Everything under `benchmarks/` is evaluation data: query sets, relevance
judgments, captured retrieval runs, and exported metrics. None of it is product
data, and none of it is read by Search, Ask, or indexing.

OmniFile has **two** evaluation tools. They share one engine but answer
different questions:

| | **Standard Benchmarks (BEIR)** | **Corpus Evaluation** |
|---|---|---|
| Corpus | public datasets (nfcorpus, scifact, arguana) | the user's own files/folders |
| Relevance from | published `qrels` (automatic) | a human, assisted by the LLM |
| Answers | "how do we compare to published baselines?" | "how well does it work on MY data?" |
| Code | `modules/benchmark/service.py` | `modules/benchmark/application/corpus_eval.py` |
| Isolated DB | `omnifile_beir_<dataset>` | `omnifile_eval_<project>` |

Both are reachable from the desktop app's **Retrieval Evaluation** page, and
BEIR is also usable headless via `scripts/eval_beir.py`.

---

## Running it (both flags are required)

The whole feature is test-mode only. Two independent gates, because the UI and
the API are separately reachable:

```bash
# Backend — registers /benchmark/* and /eval/* (absent otherwise)
OMNIFILE_ENABLE_BENCHMARK=1 python -m uvicorn omnifile.apps.api.main:app --port 8000
```

The backend also reads this from the repo-root `.env`, so setting it there is
enough. `apps/api/main.py` calls `load_local_env()` at **import** time
specifically so the router-registration check can see it.

```bash
# Frontend — VITE_ENABLE_BENCHMARK=1
cd omnifile/apps/ui && pnpm dev:test      # browser
cd omnifile/apps/ui && pnpm tauri:test    # desktop window
```

`VITE_ENABLE_BENCHMARK` lives in `omnifile/apps/ui/.env` (Vite only reads env
from the UI directory — a `VITE_*` var in the repo-root `.env` does nothing).
With it in the base `.env` the page also appears in a normal `pnpm dev`; to keep
it strictly test-gated, remove it there and rely on the `:test` scripts, which
load `.env.benchmark`. When the flag is unset the page, its route and its code
are **tree-shaken out of the bundle entirely**.

Query generation and Auto Judge need `GROQ_API_KEYS`.

---

## Data layout

```
benchmarks/
├── datasets/<id>/
│   ├── dataset.json     # metadata; a corpus-eval project adds kind/paths/dbName/status
│   └── queries.jsonl    # one query per line (no ground truth)
├── judgments/<id>.jsonl # append-only; last write per (query_id, vector_id) wins
├── runs/<id>/
│   ├── results.jsonl    # captured retrieval results, append-only
│   ├── run.json         # retrieval config + timestamps
│   └── metrics.json     # latest computed metrics
└── exports/             # generated JSON/CSV
```

A corpus-eval **project is just a dataset id**, so every existing store works
on it unchanged.

> These directories are generated output. Only `datasets/` is worth committing;
> consider gitignoring `runs/`, `judgments/`, `exports/` if you don't want run
> artifacts in review diffs.

---

## Code map

```
omnifile/modules/benchmark/
├── service.py                     # BEIR: index / score / batch / export (also used by the CLI)
├── domain/entities.py             # BenchmarkQuery, RetrievedItem, RunResult, Judgment, Label, JudgmentSource
├── domain/metrics.py              # PURE: nDCG@k, Precision@k, HitRate@k, MRR, aggregate + coverage
├── contracts/                     # IDatasetStore, IJudgmentStore, IRunStore
├── infrastructure/                # JSONL/filesystem adapters
└── application/
    ├── corpus_eval.py             # projects, corpus build, query generation, retrieval, Auto Judge
    ├── evaluation.py              # joins results × judgments -> metrics (per strategy)
    ├── runner.py, exporter.py, service.py, factory.py

omnifile/apps/api/routes/benchmark.py     # BEIR + the shared background-job runner
omnifile/apps/api/routes/corpus_eval.py   # /eval/* (reuses that job runner)
omnifile/apps/ui/src/features/benchmark/  # standard/ and corpus/ panels
```

---

## Invariants worth knowing before you change anything

**Judgments are strategy-independent.** A judgment says *this chunk is relevant
to this query* — nothing about how it was retrieved. That is why one labelling
pass scores dense, sparse and hybrid, and why the judging queue is the
deduplicated union of all three strategies' results.

**`vector_id` must cross the wire as a STRING.** It is a 63-bit blake2b hash,
beyond JavaScript's 2^53 safe-integer range. Sent as a JSON number it is
silently rounded, and a judgment posted back references a chunk that does not
exist — which presents as "the judge buttons do nothing". Any new endpoint
carrying a chunk id must serialise it as a string and parse it back to `int`.

**Only `JudgmentSource.HUMAN` is authoritative.** `GENERATED` (pre-seeded from a
query's own source chunk) and `AUTO` (Auto Judge) are suggestions; they are
marked in the UI, always editable, and a human label overwrites them and is
never overwritten. Coverage reports the split so a score built on unverified
labels can't be mistaken for a confirmed one.

**Evaluation never writes to the product index.** Search is read-only; the
isolated per-project/per-dataset database exists so retrieval is *scoped* to the
corpus being measured — otherwise the metrics mean nothing.

**Precision@k is capped by how much you've judged.** With one known-relevant
chunk per query (the state right after generation), P@k cannot exceed 1/k and is
not a measurement — nDCG, MRR and Hit-Rate are the meaningful numbers until more
results are judged.

**Long steps run as background jobs**, polled via `GET /benchmark/status/{id}`
and cancellable via `POST /benchmark/cancel/{id}`. One job at a time (409
otherwise). Both index and score spend most of their wall clock *before* any
countable unit exists (corpus download, BM25 build), so the service emits a
`phase_cb` alongside `progress_cb` and the status exposes `indeterminate` —
without that the bar sits at 0% for the whole visible run.

**Hosted rate limits are the practical constraint**, not model quality. Groq's
free tier is 30 RPM; Auto Judge caps concurrency at 3 and retries transient
failures with linear backoff. The chat API has no multi-prompt batching, so
bounded concurrency is the only throughput lever.

---

## The bundled dataset

`datasets/omnifile_cv_corpus/` — 65 hand-written queries over a 7-document
corpus (two Computer Vision courses, two ITI time-series lectures, the Lahza
capstone overview, and the Meeting Bot / Explanatory Gap decks): 27 text, 24
image, 14 hybrid. Written for the Streamlit prototype and still usable there;
the desktop Corpus Evaluation tool generates its own queries instead, from
whatever corpus you point it at.
