# OmniFile Retrieval Benchmark — Design & Project Structure (PROPOSAL)

> **Status: proposal for review.** The `benchmarks/datasets/omnifile_cv_corpus/`
> queries are written; the code below (`omnifile/modules/benchmark/`, the API
> route, and the React tab) is **not built yet** — it is the plan to approve.

This benchmark evaluates **retrieval**, not answer generation. For a query, OmniFile
retrieves exactly as it does for a normal search; the human evaluator labels each
retrieved result **Relevant / Not Relevant** (graded **Highly Relevant** reserved for
later). Judgments persist and are **reused across runs**, and metrics
(Precision@k, Hit Rate@k, MRR, BEIR-style) are computed from them.

The complete pipeline under test: document parsing → image extraction → VLM
caption/OCR → chunking → embedding → hybrid retrieval → citations. The
LLM-generated answer is **out of scope**.

---

## 1. Data layout — everything under `benchmarks/` (portable, git-diffable, JSON)

```
benchmarks/
├── README.md                          # this file
├── datasets/                          # one folder per benchmark dataset (pluggable)
│   ├── omnifile_cv_corpus/            # the corpus you provided
│   │   ├── dataset.json               # metadata + corpus stats (written)
│   │   └── queries.jsonl              # 65 queries — id, query, category, tags (written; NO ground truth)
│   └── beir_template/                 # placeholder: how a public BEIR-style dataset plugs in
│       └── README.md                  # queries.jsonl + qrels.jsonl (pre-filled judgments) → auto-scored
├── runs/                              # one folder per benchmark run (append-only history)
│   └── <run_id>/                      # run_id = <dataset>__<UTC-timestamp>
│       ├── run.json                   # dataset id, retrieval config (top_k, strategy, model), started_at
│       ├── results.jsonl              # per query: the ranked results captured at run time
│       └── metrics.json               # metrics snapshot computed from judgments at export time
├── judgments/
│   └── <dataset_id>.jsonl             # append-only relevance judgments for that dataset (the reusable asset)
└── exports/                           # generated JSON/CSV metric exports
    └── .gitkeep
```

Why files, not the product DB: judgments are the expensive human-made asset — keeping
them as plain append-only JSONL makes them portable, inspectable, diffable, trivially
exportable, and keeps benchmark data out of OmniFile's operational database. The storage
**ports** (below) mean a Postgres adapter can be added later without touching the runner,
metrics, or UI.

### Record shapes

`queries.jsonl` (one query per line — **queries only, no answers**):
```json
{"id": "q006", "query": "Find the ACF and PACF plots used to choose the AR and MA model orders.", "category": "image", "tags": ["chart", "diagram"]}
```
`category ∈ {text, image, hybrid}` (drives the breakdown metrics; `standalone_image`
is supported but unused by this corpus). `tags` are free-form descriptors
(`semantic`, `ocr`, `diagram`, `chart`, `table`, `architecture`, `screenshot`,
`enterprise`, `factual`, `code`). Neither field is ground truth about *which document
is correct* — that is what the human supplies.

`runs/<run_id>/results.jsonl` (what retrieval returned, captured so a run is reproducible
and judge-able offline):
```json
{"query_id": "q006", "results": [
  {"rank": 1, "vector_id": 8123..., "job_id": "…", "score": 0.71, "source_kind": "image",
   "image_index": 2, "page_number": 14, "path": "…/Lecture 1….pdf", "text": "…VLM caption/OCR…",
   "section_title": "image 2, page 14", "sources": ["dense","sparse"]}
]}
```

`judgments/<dataset_id>.jsonl` (append-only; last write per key wins) — **the reusable asset**:
```json
{"dataset_id": "omnifile_cv_corpus", "query_id": "q006", "vector_id": 8123...,
 "label": "relevant", "judged_at": "2026-07-25T12:00:00Z"}
```
Key = **(dataset_id, query_id, vector_id)**. `vector_id` is OmniFile's stable
deterministic chunk id (`blake2b(job:image_index:chunk_index)`), so a chunk keeps its
identity across re-index and across runs → once you label chunk *X* for query *Q*, every
future run that retrieves *X* for *Q* reuses your label. No re-labeling.
`label ∈ {not_relevant=0, relevant=1, highly_relevant=2}` stored graded from day one, so
enabling nDCG later needs no re-judging; binary metrics use `label ≥ 1`.

---

## 2. Code — a new hexagonal module `omnifile/modules/benchmark/`

Mirrors OmniFile's existing `contracts / domain / application / infrastructure` layout.

```
omnifile/modules/benchmark/
├── contracts/
│   ├── dataset_store.py     # IDatasetStore   — list datasets, load queries
│   ├── judgment_store.py    # IJudgmentStore  — get_for_query, upsert, get_all
│   └── run_store.py         # IRunStore       — create_run, save_results, load_results, save_metrics
├── domain/
│   ├── entities.py          # BenchmarkQuery, RetrievedItem, RunResult, Judgment, Label, QueryCategory
│   └── metrics.py           # PURE functions: precision_at_k, hit_rate_at_k, reciprocal_rank, aggregate()
├── application/
│   ├── runner.py            # BenchmarkRunner: random/selected query → ISearchService.search → RunResult
│   ├── evaluation.py        # EvaluationService: join results × judgments → metrics (overall + per category)
│   ├── exporter.py          # metrics/results → JSON and CSV under benchmarks/exports/
│   └── factory.py           # build_benchmark_service(...) wiring JSONL adapters + the app's search service
└── infrastructure/
    ├── jsonl_dataset_store.py
    ├── jsonl_judgment_store.py
    └── fs_run_store.py

omnifile/config/benchmark.py  # BenchmarkConfig: benchmarks_dir, active_dataset, default_top_k, k_values=[1,3,5,10]
```

**Reuse, not reinvention:** `BenchmarkRunner` calls the *same* `ISearchService`
(`app.state.search_service`) the real Search screen uses — identical hybrid dense+BM25+RRF
retrieval, citations, ranks, and `source_kind`/`image_index`. The benchmark observes the
real pipeline; it never re-implements retrieval.

### Metrics (BEIR-style, binary from Relevant/Not-Relevant)

Computed per query over its captured `results`, using judgments (a retrieved result with
no judgment yet is treated as not-relevant for scoring but flagged in the UI as "unjudged"):

- **Precision@k** = (# relevant in top *k*) / *k*
- **Hit Rate@k** (a.k.a. Success@k) = 1 if any relevant in top *k*, else 0
- **Reciprocal Rank** = 1 / rank of the first relevant result; **MRR** = mean over queries
- **Overall benchmark score** = mean **MRR** across all judged queries (headline), shown
  alongside Avg Precision@k, Avg Hit Rate@k
- Reported at **k ∈ {1, 3, 5, 10}** (configurable)
- **Breakdown** by `category`: **text**, **image**, **hybrid** (same three metrics each)
- Only queries with ≥1 judgment count; an all-not-relevant query contributes 0.
- Reserved: `highly_relevant` → **nDCG@k** with graded gains (schema already carries it).

---

## 3. API — `omnifile/apps/api/routes/benchmark.py` (wired in `main.py` lifespan)

| Method & path | Purpose |
|---|---|
| `GET  /benchmark/datasets` | list available datasets + query counts |
| `GET  /benchmark/query/random?dataset=…` | pick one random query (option: prefer unjudged) |
| `GET  /benchmark/query/{query_id}` | fetch a specific query |
| `POST /benchmark/run` | `{query_id}` → run retrieval, persist a `RunResult`, return ranked results + citations + ranks |
| `GET  /benchmark/judgments?dataset=…&query_id=…` | existing judgments (to prefill the labels) |
| `POST /benchmark/judge` | `{dataset_id, query_id, vector_id, label}` → upsert judgment (persisted, reused) |
| `GET  /benchmark/metrics?dataset=…` | aggregated metrics: overall + Precision@k / HitRate@k / MRR + text/image/hybrid breakdown |
| `GET  /benchmark/export?dataset=…&format=json\|csv` | download metrics (+ judgments) as JSON or CSV |

CORS/allowlist and the `app.state.benchmark_service` wiring follow the existing pattern in
`apps/api/main.py`.

---

## 4. UI — a new "Benchmark" tab `omnifile/apps/ui/src/features/benchmark/`

```
features/benchmark/
├── routes/BenchmarkPage.tsx
├── components/
│   ├── QueryCard.tsx        # current query + category/tags · "New random query" · "Run retrieval"
│   ├── ResultsList.tsx
│   ├── ResultRow.tsx        # rank · score · source_kind badge (📄 text / 🖼 image) · citation (doc, page) ·
│   │                        #   text snippet · [Relevant] [Not Relevant] toggle (prefilled from saved judgment)
│   ├── ImageResult.tsx      # renders a retrieved image chunk (page/image_index) with its VLM caption/OCR text
│   ├── MetricsPanel.tsx     # Overall score · Avg Precision@k · Avg HitRate@k · Avg MRR · text/image/hybrid breakdown
│   └── ExportButton.tsx     # JSON / CSV
├── hooks/use-benchmark.ts
└── state/benchmark-store.ts
```
Plus: register the route in `app/router.tsx`, add a nav entry in `app/layout/NavRail.tsx`,
and add `lib/api/real-benchmark.ts` + types (mirroring `real-search.ts`).

**Workflow:** index the corpus normally → open **Benchmark** → a random query is shown →
**Run retrieval** shows the ranked text chunks and images with citations and ranks → you
label each result **Relevant / Not Relevant** (saved instantly, reused next time) → the
**Metrics** panel updates with the overall score and the text/image/hybrid breakdown →
**Export** to JSON/CSV. The system **never** auto-decides correctness — you do.

---

## 5. Pluggability — future public benchmarks reuse everything

A new dataset is just a folder under `benchmarks/datasets/` with a `queries.jsonl`. Because
the store ports and metric functions are dataset-agnostic:

- **BEIR-style datasets** ship a `qrels` file of ground-truth judgments. A small
  `beir` loader writes those into `judgments/<dataset>.jsonl` up front, so metrics compute
  **automatically with no human labeling** — same runner, same metrics, same UI.
- **Image-retrieval datasets** work identically: `category: image`, judged the same way.
- Swapping JSONL for a Postgres store later means implementing the three `contracts/`
  ports — no change to the runner, metrics, exporter, API, or UI.

---

## 6. Query set summary (`datasets/omnifile_cv_corpus/queries.jsonl`, 65 queries)

Diverse and grounded in the real corpus content; each is a plausible enterprise question.

| Category | Count | Covers |
|---|---|---|
| `text` | 27 | semantic Q&A, factual lookups, cross-document "which document/lecture…", tables |
| `image` | 24 | diagrams, charts/plots, architecture diagrams, screenshots, OCR/code, worked-example figures |
| `hybrid` | 14 | need both prose and a figure (architecture + diagram, concept + plot) |

Tag coverage includes `semantic`, `ocr`, `diagram`, `chart`, `table`, `architecture`,
`screenshot`, `code`, `enterprise`, `factual` — matching every diversity axis requested.
`standalone_image` is intentionally empty (no standalone images in this corpus).
