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

From a fresh clone, one command:

```bash
python scripts/setup.py
```

That's it. The script:

1. Checks Python, and offers to install **Node** and **Docker** for you via your OS's
   package manager (winget / Homebrew / apt-get / dnf / pacman) if either is missing.
2. Starts the database (`docker compose up -d --wait`).
3. Creates the Python venv and installs backend dependencies.
4. Copies `.env` from the template and prompts for a Groq key (optional — Search works
   without one).
5. Installs frontend dependencies (`corepack enable pnpm` + `pnpm install`).
6. Installs **Rust**, needed only for the native desktop window (skip-able).
7. If it detects an NVIDIA GPU, installs a matching CUDA build of `torch` (skip-able,
   optional — the app already works on CPU, just slower on embeddings).

It's **idempotent** — re-run it any time after fixing something it flagged, and every
already-done step is detected and skipped. See `python scripts/setup.py --help` for flags
(`--yes` for unattended/no prompts, `--skip-rust`, `--skip-gpu`).

**Two things it can't fully finish for you, both one-time and both explained clearly by the
script if they apply:**
- **Docker Desktop**, if the script just installed it fresh, needs one manual launch (accept
  its license, let it finish starting; Windows may also need a WSL2 restart) before
  `docker compose` will work — the script tells you this and stops there; just re-run it
  after.
- On Windows, installing **Node** or **Rust** updates PATH in a way a *brand-new terminal
  isn't guaranteed to see* (Windows caches environment from your last login) — the script
  refreshes this automatically within its own run, but if it still can't find a tool it just
  installed, a full log-out/in (not just a new terminal) reliably fixes it.

See [Prerequisites](#prerequisites) for what each of these actually needs, or
[Installation](#installation) to do every step by hand instead of running the script.

Once it prints `Setup complete`, run the two long-lived processes it lists, each in its own
terminal:

```bash
. .venv/bin/activate    # Windows: .\.venv\Scripts\Activate.ps1
python -m uvicorn omnifile.apps.api.main:app --port 8000
```
```bash
cd omnifile/apps/ui && pnpm tauri dev
```

The desktop window opens. Add a folder in **Library**, then use **Search** and **Ask**.

---

## Prerequisites

Everything below is what `scripts/setup.py` installs or checks — read this if you want to
know exactly what's happening, or if something needs a manual step it can't do for you.

| Needed for | Requirement | Setup script |
|---|---|---|
| Database | **Docker Desktop** — *or* a local PostgreSQL with `pgvector` available | ✅ installs it; you launch it once if freshly installed |
| Everything | **Node.js 18+** (pnpm comes from `corepack enable pnpm`) | ✅ installs and verifies it |
| Everything | **Python 3.10+** | ✅ checked, not installed — get it from [python.org](https://python.org) first |
| Ask, image analysis, query generation | A free **[Groq API key](https://console.groq.com/keys)**. Search works without it | ✅ prompted for during setup |
| Desktop window only | **Rust**; on Windows also the *Desktop development with C++* workload | ✅ Rust yes; the C++ workload is only detected, with a link if missing |
| Faster embeddings (optional) | NVIDIA GPU + matching CUDA torch build | ✅ auto-detected and installed |

You can skip Rust entirely and run the UI in a browser with `pnpm dev` — everything works
except the native folder picker (see [Usage](#usage)).

### Docker

Runs PostgreSQL with the `pgvector` extension — the only backing service OmniFile needs. The
API and desktop app themselves run natively, not in a container; see
[docs/DOCKER.md](docs/DOCKER.md) for why.

If you'd rather install it yourself instead of letting the setup script do it:
**[docker.com/products/docker-desktop](https://www.docker.com/products/docker-desktop/)**
(Windows/macOS), or [Docker Engine](https://docs.docker.com/engine/install/) directly on
Linux (add your user to the `docker` group afterwards: `sudo usermod -aG docker $USER`, then
log out/in). On Windows, accept the WSL2 backend when the installer offers it.

Either way, **start Docker Desktop and wait for it to report "running"** (the whale icon
settles in the system tray) before running `docker compose` commands — they fail outright if
the daemon isn't up yet. Verify with:
```bash
docker run hello-world
```

**Already have a native PostgreSQL install?** This is the single most common setup snag, and
it's sneakier on Windows than the error message suggests — see
[Troubleshooting](#troubleshooting) below.

### Node.js

Needed for the frontend (`pnpm`, which ships via Node's `corepack`) — required even if you
only ever use the browser UI (`pnpm dev`), not the native desktop window.

If installing yourself instead of via the setup script: get Node 18+ from
[nodejs.org](https://nodejs.org/), or via [nvm](https://github.com/nvm-sh/nvm) (macOS/Linux)
/ [nvm-windows](https://github.com/coreybutler/nvm-windows) (Windows) if you want to manage
multiple versions. **Open a new terminal after installing** (or, on Windows, see the PATH
note in [Quick start](#quick-start) if a new terminal still doesn't see it), then verify:
```bash
node --version      # v18.x or newer
corepack --version  # ships with Node 16.9+; `npm install -g corepack` if missing
```

---

## Installation

`scripts/setup.py` (see [Quick start](#quick-start)) does everything below for you,
including installing Docker and Node themselves. This section is for doing it by hand, or
understanding exactly what the script did.

### Database

With Docker installed and running (see [Prerequisites](#docker)):

```bash
docker compose up -d --wait      # returns only once the database is genuinely ready
```

Only PostgreSQL is containerised; the backend and desktop app run natively so they can read
your local files. Full detail, including the port-5432 conflict: [docs/DOCKER.md](docs/DOCKER.md).

<details>
<summary>Prefer a local PostgreSQL install instead of Docker?</summary>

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

On Windows, `corepack enable pnpm` needs write access to Node's install directory
(`C:\Program Files\nodejs`) — if it fails with `EPERM`, re-run from an **Administrator**
terminal.

### GPU acceleration (optional)

`pip install -e .` always resolves `torch` to the **CPU-only** build — PyPI hosts no CUDA
wheels, and pinning one would break machines without an NVIDIA GPU. To use a GPU:

```bash
nvidia-smi          # note the "CUDA Version: X.Y" in the header

# install a torch build for a CUDA version <= that. --force-reinstall is required:
# pip matches on version number alone (ignoring the +cpu/+cu130 suffix), so without it
# pip reports "already satisfied" and installs nothing. This is a ~2GB download (it bundles
# the CUDA runtime) -- --timeout/--retries help on an ordinary connection.
pip install --index-url https://download.pytorch.org/whl/cu130 torch==2.13.0 \
  --force-reinstall --timeout 120 --retries 5
```

```bash
python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

`sentence-transformers` auto-detects CUDA; no code changes needed. Confirmed working:
`torch==2.13.0+cu130` on a GTX 1650 SUPER, ~6× embedding throughput vs CPU. This step is
fully optional — CPU-only torch works fine, just slower.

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

- **`METADATA_DATABASE_URL`** — matches the Docker defaults out of the box. Change the port
  in it only if you moved `OMNIFILE_POSTGRES_PORT` (see the port-5432 note in
  [Troubleshooting](#troubleshooting) — it's common enough to read even if nothing's
  failed yet).
- **`GROQ_API_KEY`** — needed for Ask, image analysis, and query generation. Search works
  without it.
- **`GROQ_API_KEYS`** *(optional, commented out by default)* — a comma-separated list.
  Image analysis rotates across them, which matters because a large index makes far more
  VLM calls than one key's rate limit allows. Leave it commented unless you have real keys
  to put there — uncommenting it with placeholder values makes the VLM client rotate
  through fake keys instead of falling back to `GROQ_API_KEY`.
- **`OMNIFILE_ENABLE_BENCHMARK=1`** *(optional)* — exposes the evaluation tooling; see
  [Retrieval evaluation](#retrieval-evaluation-test-mode).

`.env.example` documents every variable, including the cloud-only ones.

> `.env` is authoritative: it **overrides** variables already exported in your shell. That
> is deliberate (an exported value silently shadowing the file has cost real debugging
> time), but it means a deployment should ship without a `.env` file rather than rely on
> environment variables winning.

---

## Running

Two processes, two terminals — same commands as [Quick start](#quick-start).

```bash
# Terminal 1 — backend (leave running)
. .venv/bin/activate    # Windows: .\.venv\Scripts\Activate.ps1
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

**Backend crashes on startup with `extension "vector" is not available`**
You have a native PostgreSQL install *and* the Docker container both listening on port
5432 — on Windows in particular, both can end up bound simultaneously without
`docker compose up` ever reporting an error, because the container's own healthcheck runs
*inside* the container and never touches the host port. New connections from the host
(the backend, `psql`, anything) can silently land on the native server instead, which
doesn't have `pgvector` installed. Check which is actually answering:
```bash
docker ps                    # confirms the container is up
netstat -ano | grep 5432     # Windows: two different PIDs both LISTENING means the conflict
```
Fix by moving the container to another port — leaves your native install untouched:
```dotenv
# .env
OMNIFILE_POSTGRES_PORT=5433
METADATA_DATABASE_URL=postgresql://postgres:123@localhost:5433/omnifile_test
```
then `docker compose down && docker compose up -d --wait`. (Stopping the native service
instead also works, but touches something you may still need — see
[docs/DOCKER.md](docs/DOCKER.md#if-you-already-have-postgresql-on-5432) for that route.)

**`docker compose up` fails outright (not the silent case above)**
Either the daemon isn't running yet (start Docker Desktop, wait for it to report
"running"), or something else already has the port and *this time* the bind genuinely
fails. Same two fixes as above, with more detail in
[docs/DOCKER.md](docs/DOCKER.md#if-you-already-have-postgresql-on-5432).

**The app shows "Backend unavailable"**
The backend isn't running or crashed at startup — check its terminal for the real error
(often the port-5432 issue above). It also takes tens of seconds on first start while the
embedding model loads — `/health` doesn't answer until then.

**`corepack enable pnpm` fails with `EPERM`**
Windows-only: `corepack` needs write access to Node's install directory
(`C:\Program Files\nodejs`) to place the `pnpm` shim. Re-run from an **Administrator**
terminal. `scripts/setup.py` surfaces this exact error and fix if it hits it.

**`pnpm: command not found` (and the above doesn't apply)**
Run `corepack enable pnpm` (Node ships corepack).

**Just installed Node, Rust, or Docker, but a new terminal still doesn't see it (Windows)**
"Open a new terminal" is the usual advice, but on Windows it isn't always enough: a new
console typically inherits its environment from `explorer.exe`, which only refreshes PATH
on login — a change an installer just made to the registry may not be visible even in a
brand-new window. `scripts/setup.py` refreshes PATH from the registry itself within its own
run, so this mostly only bites you outside the script. If it persists, fully log out and
back in (not just a new terminal), or check the tool's known install directory directly
(e.g. `C:\Program Files\nodejs`) to confirm it's actually there.

**`pnpm tauri dev` fails with `cargo metadata … program not found`**
Rust isn't installed, or your terminal predates the install (see the PATH note above).
Install from [rustup.rs](https://rustup.rs) (or re-run `scripts/setup.py`), then open a
**new** terminal. Windows also needs the *Desktop development with C++* workload. If you
don't need the native window, `pnpm dev` requires none of this.

**GPU torch install times out or fails to download**
The wheel is ~2GB (it bundles the CUDA runtime), so an ordinary connection can trip pip's
default timeout well before it finishes. This step is entirely optional — the app already
works on the CPU-only torch from the backend install, just slower on embeddings. Retry with
a longer timeout (`pip install ... --timeout 120 --retries 5`, see
[GPU acceleration](#gpu-acceleration-optional)) once on a better connection, or just skip it
and move on.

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
