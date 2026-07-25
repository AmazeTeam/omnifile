# OmniFile

OmniFile turns a folder of unstructured files into answerable knowledge. It runs a concurrent
pipeline (**discovery → extraction → chunking → embedding → storage**), storing metadata, chunk
text, and vector embeddings all in PostgreSQL (via the pgvector extension), then lets you
**search** it (dense + BM25, fused with Reciprocal Rank Fusion) and **ask an LLM questions** that
are answered — with citations — from your own documents.

Everything is runnable from a browser UI; the command-line tools remain for scripting and CI.

---

## Quick start

```bash
# 1. install (everything: dev + UI + benchmark)
python -m venv .venv && . .venv/bin/activate        # Windows: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev,demo,eval]"

# 2. point at a throwaway PostgreSQL database (+ Groq key for the LLM answers)
createdb omnifile_test
cp .env.example .env                                 # then edit it — see Configuration

# 3. launch the UI
streamlit run e2e/app.py                             # opens http://localhost:8501
```

In the UI: **Search** to index a folder and search it, **Ask** to get LLM answers over that folder,
**Benchmark** to evaluate retrieval quality on BEIR, **Settings** for the LLM provider/model.

---

## Prerequisites

| Need | For |
|---|---|
| **Python 3.10+** | everything |
| **PostgreSQL** | indexing, search, LLM answers, the benchmark (the DB-backed tests skip without it) |
| **A Groq API key** (free) | the LLM answering feature only — search works without it |

---

## Installation

```bash
python -m venv .venv
. .venv/bin/activate                 # bash / zsh
.\.venv\Scripts\Activate.ps1         # Windows PowerShell
pip install -e ".[dev,demo,eval]"
```

Pick only the extras you need — they combine:

| Command | Adds | For |
|---|---|---|
| `pip install -e .` | runtime only | indexing, search, LLM answers |
| `pip install -e ".[dev]"` | `pytest` | running the tests |
| `pip install -e ".[demo]"` | `streamlit` | the browser UI |
| `pip install -e ".[eval]"` | `datasets` | the BEIR benchmark |

> Always run `python` / `pytest` through the virtualenv. A `ModuleNotFoundError` for
> `sentence_transformers`, `pgvector`, etc. almost always means a different interpreter — check with
> `python -c "import sys; print(sys.executable)"`.

---

## Configuration (`.env`)

No credentials live in source. Copy the template and fill in two values:

```bash
cp .env.example .env                 # Windows: Copy-Item .env.example .env
```

```dotenv
# Required for indexing / search / benchmark. The schema is created on first connect.
METADATA_DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/omnifile_test

# Required only for the LLM "Ask" feature (Groq is OpenAI-compatible; free tier available).
GROQ_API_KEY=gsk_your_key_here
```

Every entry point loads `.env` automatically. An already-exported variable takes precedence, so you
can override per-session. If `METADATA_DATABASE_URL` is unset, the DB-backed tests skip themselves.

> **Use a throwaway database.** The benchmark and the `real_e2e.py` demo drop and recreate their
> tables. Keep `.env` aimed at something disposable (e.g. `omnifile_test`).

---

## Using OmniFile

### The UI (recommended)

```bash
streamlit run e2e/app.py             # needs the [demo] extra
```

A four-page testing tool — a thin client over the real pipeline:

| Page | What it does | Needs |
|---|---|---|
| **Search** | Index a folder (live progress) and run hybrid search over it | PostgreSQL |
| **Ask** | LLM answers your questions from the indexed folder, with citations + the passages used | PostgreSQL + `GROQ_API_KEY` |
| **Benchmark** | Index / score BEIR datasets and compare dense vs sparse vs hybrid | PostgreSQL |
| **Settings** | LLM provider (Groq / Ollama), model, temperature, defaults | — |

> The **Ask** page answers only from your indexed folder. The **Benchmark** page is
> evaluation-only — it uses separate databases and never touches the LLM.

### Command-line tools

| Command | What it does | Needs PostgreSQL |
|---|---|---|
| `python -m omnifile.apps.worker.main <folder>` | Index a folder (add `--no-recursive` for top level only) | Yes |
| `python -m omnifile.apps.scheduler.main [database_url]` | Housekeeping: clean finished jobs, recover stuck ones | Yes |
| `python scripts/real_e2e.py [folder]` | No-mocks demo: index → inspect every store → live search → cleanup | Yes |

---

## Benchmarking retrieval (BEIR)

`scripts/eval_beir.py` is the project's only RAG benchmark. It scores dense vs sparse vs hybrid
against BEIR datasets with real relevance judgments, so the numbers compare to published baselines.
**Indexing and scoring are separate** — build a large index once, score it many times.

```bash
pip install -e ".[eval]"                                       # installs `datasets`

python scripts/eval_beir.py list                               # datasets + time estimates
python scripts/eval_beir.py index --dataset scifact --embed-workers 8   # build once (minutes)
python scripts/eval_beir.py score --dataset scifact            # score (seconds, repeatable)
python scripts/eval_beir.py score --dataset scifact --queries 0         # full, definitive
python scripts/eval_beir.py run   --dataset nfcorpus           # index then score in one go
```

Reports **nDCG@10**, Recall@k, MRR, latency, and indexing throughput (docs/sec).

> **Isolated by design.** Each dataset gets its own database `omnifile_beir_<dataset>` (auto-derived
> from `METADATA_DATABASE_URL` and auto-created); artifacts live under `data/beir/<dataset>/`
> (gitignored). `score` is read-only; `index` refuses to overwrite an existing index without
> `--force`. See [`docs/retrieval.md`](docs/retrieval.md) for details.

---

## Tests

```bash
pytest                       # whole suite
pytest tests/unit            # unit tests only — no database required
pytest tests/integration     # end-to-end pipeline tests — needs PostgreSQL
```

DB-backed tests **skip automatically** when `METADATA_DATABASE_URL` is unset, so a plain `pytest`
passes on a machine without a database (it just runs fewer tests).

> Don't run the tests and the benchmark at the same time — they share the database.

---

## Documentation

- [`docs/1.SYSTEM.md`](docs/1.SYSTEM.md) — high-level design · [`docs/2.DECISIONS.md`](docs/2.DECISIONS.md) — architectural decisions · [`docs/3.COMPONENTS.md`](docs/3.COMPONENTS.md) — subsystems · [`docs/indexing/`](docs/indexing/) — the indexing engine and pipeline stages.
- [`docs/retrieval.md`](docs/retrieval.md) — the retrieval layer, chunk store, and benchmark **as built**. [`docs/retrieval_design.md`](docs/retrieval_design.md) is the earlier design draft (see the banner at its top).
- [`omnifile/apps/api_cloud/HANDOFF.md`](omnifile/apps/api_cloud/HANDOFF.md) — the cloud backend: architecture, full setup (Google Cloud Console + PostgreSQL), environment variables, milestone log, known issues. Separate process, separate database, separate install extra (`pip install -e ".[cloud]"`) from everything above — desktop is unaffected by it. Architecture rationale: [`omnifile/apps/api_cloud/adr/`](omnifile/apps/api_cloud/adr/).
- [`omnifile/apps/ui`](omnifile/apps/ui) is the one frontend for **both** backends — a Settings-page toggle switches it between desktop's `apps/api` and cloud's `apps/api_cloud` (`pnpm dev`, `http://localhost:1420`). See the cloud `HANDOFF.md`'s Milestone 4 section for what that integration covers.
- **OmniFile is one product, not separate desktop/cloud/UI tracks.** [`docs/DESKTOP_CLOUD_INTEGRATION.md`](docs/DESKTOP_CLOUD_INTEGRATION.md) is the authoritative statement of that policy and what's actually shared vs. kept separate. [`docs/UI_ARCHITECTURE.md`](docs/UI_ARCHITECTURE.md), [`docs/CLOUD_ARCHITECTURE.md`](docs/CLOUD_ARCHITECTURE.md), and [`docs/SETTINGS_ARCHITECTURE.md`](docs/SETTINGS_ARCHITECTURE.md) cover the frontend, cloud backend, and the one Settings page that spans both, respectively. [`docs/DEVELOPMENT_WORKFLOW.md`](docs/DEVELOPMENT_WORKFLOW.md) covers running/testing/extending the whole stack day to day.
