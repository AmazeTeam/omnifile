# OmniFile

OmniFile turns a folder of unstructured files into answerable knowledge: point it at a
folder, then **search** it (hybrid dense + BM25 retrieval) or **ask questions** answered —
with citations — from your own documents. Images inside those documents are read by a
vision model and become searchable text too.

The product is a **React + Tauri desktop app** talking to a local **FastAPI** backend.
Everything runs on your machine; documents never leave it except for the LLM calls you
configure.

---

## Quick start

From a fresh clone, four steps. Details for each are in the sections below.

```bash
# 1. Database (Docker) — PostgreSQL with pgvector, nothing to install
docker compose up -d --wait

# 2. Backend dependencies
python -m venv .venv && . .venv/bin/activate    # Windows: .\.venv\Scripts\Activate.ps1
pip install -e .

# 3. Configuration
cp .env.example .env                            # Windows: Copy-Item .env.example .env
#    then put your Groq key in .env (only needed for Ask)

# 4. Frontend dependencies
corepack enable pnpm
cd omnifile/apps/ui && pnpm install
```

Then run the two processes, in separate terminals:

```bash
python -m uvicorn omnifile.apps.api.main:app --port 8000
```
```bash
cd omnifile/apps/ui && pnpm tauri dev
```

The desktop window opens. Add a folder in **Library**, then use **Search** and **Ask**.

---

## Prerequisites

| Needed for | Requirement |
|---|---|
| Everything | **Python 3.10+** |
| Everything | **Node.js 18+** (pnpm comes from `corepack enable pnpm`) |
| Database | **Docker Desktop** — *or* a local PostgreSQL with `pgvector` available |
| Ask, image analysis, query generation | A free **[Groq API key](https://console.groq.com/keys)**. Search works without it |
| Desktop window only | **Rust** ([rustup.rs](https://rustup.rs)); on Windows also the *Desktop development with C++* workload from [VS Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) |

You can skip Rust entirely and run the UI in a browser with `pnpm dev` — everything works
except the native folder picker (see [Usage](#usage)).

---

## Installation

### Database

Docker is the recommended path — it gives you PostgreSQL with the `pgvector` extension
already present, which is the fiddly part of a manual install:

```bash
docker compose up -d --wait      # returns only once the database is genuinely ready
```

The defaults match `.env.example`, so no configuration is needed. Only PostgreSQL is
containerised; the backend and desktop app run natively so they can read your local files.
See [`docs/DOCKER.md`](docs/DOCKER.md) — **especially if you already have PostgreSQL on
port 5432**, which is the most common setup problem.

<details>
<summary>Prefer a local PostgreSQL install?</summary>

Create an empty database; OmniFile creates its own tables and the `vector` extension on
first connect.

```bash
createdb omnifile_test
```

On Windows, `createdb` is often not on PATH — add PostgreSQL's `bin/` folder (e.g.
`C:\Program Files\PostgreSQL\17\bin`), or run `CREATE DATABASE omnifile_test;` from any
client. The `pgvector` extension must be installed for the server.
</details>

### Backend

```bash
python -m venv .venv && . .venv/bin/activate    # Windows: .\.venv\Scripts\Activate.ps1
pip install -e .
```

`pip install -e .` is everything the app needs. Optional extras add tooling only, and
combine (`pip install -e ".[dev,demo]"`):

| Extra | Adds | For |
|---|---|---|
| `.[dev]` | `pytest` | running the tests |
| `.[demo]` | `streamlit` | the Streamlit console (`e2e/`) |
| `.[eval]` | `datasets`, `ragas` | BEIR benchmarking |
| `.[agentic]` | `langgraph` | the folder-organization agent |
| `.[cloud]` | `authlib`, `cryptography`, … | the separate cloud backend |

> Always run `python` / `pytest` through the virtualenv. A `ModuleNotFoundError` for
> `sentence_transformers` or `pgvector` almost always means a different interpreter —
> check with `python -c "import sys; print(sys.executable)"`.

### Frontend

```bash
corepack enable pnpm                  # pnpm ships with Node via corepack
cd omnifile/apps/ui && pnpm install
```

### GPU acceleration (optional)

`pip install -e .` always resolves `torch` to the **CPU-only** build — PyPI hosts no CUDA
wheels, and pinning one would break machines without an NVIDIA GPU. To use a GPU:

```bash
nvidia-smi          # note the "CUDA Version: X.Y" in the header

# install a torch build for a CUDA version <= that. --force-reinstall is required:
# pip matches on version number alone (ignoring the +cpu/+cu130 suffix), so without it
# pip reports "already satisfied" and installs nothing.
pip install --index-url https://download.pytorch.org/whl/cu130 torch==2.13.0 --force-reinstall
```

```bash
python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

`sentence-transformers` auto-detects CUDA; no code changes needed. Confirmed working:
`torch==2.13.0+cu130` on a GTX 1650 SUPER, ~6× embedding throughput vs CPU.

---

## Configuration

All configuration lives in a gitignored `.env` at the repo root. Copy the template and
edit:

```bash
cp .env.example .env                # Windows: Copy-Item .env.example .env
```

The two that matter for normal use:

```dotenv
METADATA_DATABASE_URL=postgresql://postgres:123@localhost:5432/omnifile_test
GROQ_API_KEY=gsk_your_key_here
```

- **`METADATA_DATABASE_URL`** — already matches the Docker defaults. Change it only if you
  moved the database port or use a local PostgreSQL with different credentials.
- **`GROQ_API_KEY`** — needed for Ask, image analysis, and query generation. Search works
  without it.
- **`GROQ_API_KEYS`** *(optional)* — a comma-separated list. Image analysis rotates across
  them, which matters because a large index makes far more VLM calls than one key's rate
  limit allows.
- **`OMNIFILE_ENABLE_BENCHMARK=1`** *(optional)* — exposes the evaluation tooling; see
  [Retrieval evaluation](#retrieval-evaluation-test-mode).

`.env.example` documents every variable, including the cloud-only ones.

> `.env` is authoritative: it **overrides** variables already exported in your shell. That
> is deliberate (an exported value silently shadowing the file has cost real debugging
> time), but it means a deployment should ship without a `.env` file rather than rely on
> environment variables winning.

---

## Running

Two processes, two terminals.

```bash
# Terminal 1 — backend (leave running)
python -m uvicorn omnifile.apps.api.main:app --port 8000
```

Confirm it is up: `curl http://127.0.0.1:8000/health` → `{"reachable":true}`. First start
takes a while — it loads the embedding model.

```bash
# Terminal 2 — desktop app
cd omnifile/apps/ui
pnpm tauri dev        # native window (needs Rust)
# or
pnpm dev              # browser at http://localhost:1420 (no Rust needed)
```

### Usage

- **Library** — **Add folder** picks a folder of documents (`.txt .md .csv .pdf .docx
  .pptx` and image files). Indexing runs in the background with live progress.
- **Search** — hybrid keyword + semantic search over everything indexed, grouped by file.
- **Ask** — a plain-language question; the answer cites the documents it came from, and
  refuses rather than guessing when nothing relevant is indexed.
- **Settings** — AI provider (Groq or a local Ollama), model, temperature, result count,
  interface scale. Changes apply immediately, no restart.

**Browser mode caveat:** `pnpm dev` has no native folder picker, so **Add folder** does
nothing there. Index from the command line instead — Search and Ask will see the results:

```bash
python -m omnifile.apps.worker.main /path/to/folder      # --no-recursive for top level only
```

### Keyboard

`Ctrl/Cmd +` / `-` / `0` — zoom the interface. The level persists across restarts.

---

## Development

```bash
pip install -e ".[dev]"
pytest                       # whole suite (242 tests)
pytest tests/unit            # no database required
pytest tests/integration     # needs PostgreSQL
```

```bash
cd omnifile/apps/ui
pnpm build                   # tsc -b && vite build
pnpm lint
pnpm test                    # vitest
```

Database-backed tests skip themselves when `METADATA_DATABASE_URL` is unset. Don't run the
test suite and a BEIR benchmark simultaneously — they share the database.

[`docs/DEVELOPMENT_WORKFLOW.md`](docs/DEVELOPMENT_WORKFLOW.md) covers day-to-day work
across the whole stack.

### Optional background services

```bash
python -m omnifile.apps.scheduler.main       # housekeeping: prune buffers, retry failures
streamlit run e2e/app.py                     # Streamlit console (needs .[demo])
```

The scheduler is optional for normal use — the indexing engine already reclaims stuck jobs
on startup. It matters for buffer cleanup and retry backoff over long runs.

---

## Retrieval evaluation (test mode)

OmniFile ships two tools for measuring retrieval quality. Both are **test-mode only** —
with the flags unset, the page, its route, and its code are absent from the build and the
endpoints are not registered.

```bash
# backend
OMNIFILE_ENABLE_BENCHMARK=1 python -m uvicorn omnifile.apps.api.main:app --port 8000
#   (or just set OMNIFILE_ENABLE_BENCHMARK=1 in .env)

# frontend
cd omnifile/apps/ui && pnpm tauri:test        # or: pnpm dev:test for the browser
```

A **Retrieval Evaluation** entry appears in the nav, hosting:

- **Standard Benchmarks (BEIR)** — public datasets with published relevance judgments, so
  scoring is automatic. Answers *"how does our retrieval compare?"*
- **Corpus Evaluation** — your own documents, with LLM-generated queries and your own
  relevance judgments, plus an LLM **Auto Judge** that pre-labels results as suggestions.
  Answers *"how well does it work on my data?"*

BEIR is also available headless:

```bash
pip install -e ".[eval]"
python scripts/eval_beir.py list
python scripts/eval_beir.py index --dataset scifact --embed-workers 8   # build once
python scripts/eval_beir.py score --dataset scifact                     # score many times
python scripts/eval_beir.py batch --export results.csv                  # all datasets
```

Each dataset is indexed into its own database (`omnifile_beir_<dataset>`, auto-created), so
benchmarking never touches your own index. Full detail:
[`benchmarks/README.md`](benchmarks/README.md).

---

## Troubleshooting

**`docker compose up` fails to bind port 5432**
Something already listens there — usually a local PostgreSQL install. Either stop it, or
move the container and update `METADATA_DATABASE_URL` to match. Both routes, with commands,
are in [`docs/DOCKER.md`](docs/DOCKER.md).

**The app shows "Backend unavailable"**
The backend isn't running or crashed at startup. Check its terminal. It also takes tens of
seconds on first start while the embedding model loads — `/health` doesn't answer until
then.

**`pnpm: command not found`**
Run `corepack enable pnpm` (Node ships corepack). On Windows this may need an
Administrator terminal once.

**`pnpm tauri dev` fails with `cargo metadata … program not found`**
Rust isn't installed, or your terminal predates the install. Install from
[rustup.rs](https://rustup.rs), then open a **new** terminal. Windows also needs the
*Desktop development with C++* workload. If you don't need the native window, `pnpm dev`
requires none of this.

**Library is empty after switching to Docker**
The container is a different, empty database — anything indexed earlier lives in your old
PostgreSQL. Re-index, or migrate with `pg_dump`/`psql` ([`docs/DOCKER.md`](docs/DOCKER.md)).

**Ask says it can't answer**
Nothing indexed yet, or the query matches nothing. Ask deliberately refuses instead of
answering from the model's own knowledge.

**Settings → Test Connection fails**
Check `GROQ_API_KEY` in `.env`, or that Ollama is running if you switched providers.

**`ModuleNotFoundError` for an installed package**
Wrong interpreter. Verify with `python -c "import sys; print(sys.executable)"`.

---

## Project structure

```
omnifile/
├── apps/            runnable entry points
│   ├── api/         FastAPI backend for the desktop app
│   ├── api_cloud/   separate cloud backend (Google Drive)
│   ├── ui/          React + Tauri frontend (serves both backends)
│   ├── worker/      CLI indexer
│   └── scheduler/   housekeeping loop
├── modules/         the domain, hexagonal (contracts / domain / application / infrastructure)
│   ├── text_indexing/   the pipeline: discovery → extract → embed → store
│   ├── image_analysis/  VLM captioning + OCR for images
│   ├── retrieval/       dense + BM25 + RRF fusion, reranking
│   ├── generation/      LLM answering with citations
│   ├── benchmark/       BEIR + corpus evaluation
│   └── ...
└── config/          all tunables, detached from implementation
```

Business logic lives in `modules/` behind explicit ports; `apps/` only wires and runs it.

---

## Documentation

**Start here**
- [`docs/CHANGELOG.md`](docs/CHANGELOG.md) — what changed and *why*, newest first
- [`docs/DEVELOPMENT_WORKFLOW.md`](docs/DEVELOPMENT_WORKFLOW.md) — day-to-day development
- [`docs/DOCKER.md`](docs/DOCKER.md) — the containerised database

**Architecture**
- [`docs/1.SYSTEM.md`](docs/1.SYSTEM.md) · [`docs/2.DECISIONS.md`](docs/2.DECISIONS.md) ·
  [`docs/3.COMPONENTS.md`](docs/3.COMPONENTS.md) — design, decisions, subsystems
- [`docs/components/`](docs/components/) — per-subsystem detail, including
  [`desktop_app.md`](docs/components/desktop_app.md)
- [`docs/indexing/`](docs/indexing/) — the indexing engine and each pipeline stage
- [`docs/retrieval.md`](docs/retrieval.md) — retrieval and the chunk store, as built
  ([`retrieval_design.md`](docs/retrieval_design.md) is the earlier design draft)
- [`docs/image_indexing.md`](docs/image_indexing.md) — how images become searchable text
- [`docs/UI_ARCHITECTURE.md`](docs/UI_ARCHITECTURE.md) ·
  [`docs/SETTINGS_ARCHITECTURE.md`](docs/SETTINGS_ARCHITECTURE.md)

**Evaluation**
- [`benchmarks/README.md`](benchmarks/README.md) — both evaluation tools, data layout, and
  the invariants to know before changing them

**Cloud** — a separate backend, separate database, separate install extra; desktop is
unaffected by it.
- [`omnifile/apps/api_cloud/HANDOFF.md`](omnifile/apps/api_cloud/HANDOFF.md) — setup and
  architecture · [`docs/CLOUD_ARCHITECTURE.md`](docs/CLOUD_ARCHITECTURE.md) ·
  [`docs/DESKTOP_CLOUD_INTEGRATION.md`](docs/DESKTOP_CLOUD_INTEGRATION.md) — what is shared
  vs. deliberately kept separate

**Working with Claude** — [`CLAUDE.md`](CLAUDE.md) is the onboarding brief for AI sessions.
