# OmniFile

OmniFile turns a folder of unstructured files into answerable knowledge: index a folder, then
**search** it (dense + BM25 hybrid retrieval) or **ask questions** answered — with citations —
from your own documents.

The product is a **React/Tauri app** backed by a **FastAPI** service; both are covered below.
(`e2e/`'s Streamlit app and the CLI tools are older internal tooling — see [Other tools](#other-tools).)

---

## Install dependencies

Two separate ecosystems — a Python install and a Node install can't be merged into a single
command, so this is as few commands as it can be: one per side.

```bash
# Backend (Python)
python -m venv .venv && . .venv/bin/activate    # Windows: .\.venv\Scripts\Activate.ps1
pip install -e .

# Frontend (Node)
cd omnifile/apps/ui && pnpm install
```

`pip install -e .` alone is everything the backend needs — FastAPI, retrieval, embedding, all of
it. `pytest` / `streamlit` / BEIR's `datasets` are separate opt-in extras (`.[dev]`, `.[demo]`,
`.[eval]`) for the tooling under [Other tools](#other-tools), not the website.

### Prerequisites

- **Python 3.10+**
- **Node.js + [pnpm](https://pnpm.io/installation)**
- **PostgreSQL** with the `pgvector` extension available
- **A free [Groq API key](https://console.groq.com/keys)** — only needed for Ask; Search works without it
- **Desktop app only:** the Rust toolchain — [rustup.rs](https://rustup.rs); on Windows also the "Desktop development with C++" workload from [VS Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/)

## Configure

```bash
createdb omnifile_test              # a throwaway Postgres database
cp .env.example .env                # Windows: Copy-Item .env.example .env
```

> **`createdb: command not found`?** On Windows, Postgres's installer often doesn't add its
> `bin/` folder to PATH. Add it (e.g. `C:\Program Files\PostgreSQL\16\bin`), or create the
> database with any client you already have: `CREATE DATABASE omnifile_test;`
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

### GPU acceleration (optional)

`pip install -e .` always resolves `torch` to the **CPU-only** build — PyPI doesn't host CUDA
wheels, and pinning one here would break installs on machines with no NVIDIA GPU (or a different
CUDA version). If you have a CUDA-capable GPU, install the matching build afterwards:

```bash
# check your driver's max supported CUDA version first
nvidia-smi                           # look for "CUDA Version: X.Y" in the header

# then install a torch build for a CUDA version <= that (cu126/cu130/cu132 etc.)
# --force-reinstall is required: `pip install -e .` already satisfied "torch==2.13.0"
# with the CPU build, and pip matches on version number only (ignoring the +cpu/+cu130
# local suffix), so without this flag it reports "already satisfied" and installs nothing
pip install --index-url https://download.pytorch.org/whl/cu130 torch==2.13.0 --force-reinstall
```

`sentence-transformers` auto-detects CUDA — no code changes needed. Verify it took:

```bash
python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

Confirmed working: `torch==2.13.0+cu130` on a GTX 1650 SUPER, ~6x embedding throughput vs CPU.

---

## Configuration (`.env`)

Fill in `.env`:

```dotenv
METADATA_DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/omnifile_test
GROQ_API_KEY=gsk_your_key_here
```

The schema (including the `vector` extension) is created automatically on first connect.

## Run the server

```bash
python -m uvicorn omnifile.apps.api.main:app --port 8000    # leave this running
```

Confirm it's up: `curl http://127.0.0.1:8000/health` → `{"reachable":true}`.

In a second terminal:

```bash
cd omnifile/apps/ui
pnpm dev           # http://localhost:1420 in a browser — see the note below
# or, for the desktop app window (needs the Rust toolchain prerequisite above):
pnpm tauri dev
```

> **`pnpm tauri dev` fails with `cargo metadata ... program not found` (or `'cargo' is not
> recognized`)?** The Rust toolchain isn't installed, or your terminal was opened before
> installing it. Install it from [rustup.rs](https://rustup.rs) (Windows also needs the "Desktop
> development with C++" workload from
> [VS Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/)), then open a new
> terminal and retry. If you don't need the desktop window, `pnpm dev` needs none of this.

## Use the website

- **Library** — click **Add folder** and pick a folder of documents (`.txt .md .csv .pdf .docx .pptx`). Indexing runs in the background with live status.
  - *Browser mode only:* folder picking isn't built for the web yet, so **Add folder** won't work there. Index from the command line instead: `python -m omnifile.apps.worker.main /path/to/folder` (with the backend's `.env` pointed at the same database). Search and Ask will see the results — Library's own list just won't, since folder tracking there is a desktop-only concept for now.
- **Search** — hybrid (keyword + semantic) search over everything indexed, grouped by file.
- **Ask** — ask a question in plain language; answers cite the source documents they came from.
- **Settings** — AI provider (Groq cloud / local Ollama), model, temperature, default result count. Changes apply immediately, no restart needed.

### Troubleshooting

- **"Backend unavailable"** — the backend isn't running, or crashed on startup; check its terminal output.
- **Ask says it can't answer** — nothing is indexed yet, or your query doesn't match any indexed content.
- **Test Connection fails in Settings** — check `GROQ_API_KEY` in `.env`, or that Ollama is running locally if you switched providers.

---

## Other tools

Older/internal tooling — not the product above.

| Tool | Command | Needs |
|---|---|---|
| CLI indexer | `python -m omnifile.apps.worker.main <folder>` (`--no-recursive` for top level only) | PostgreSQL |
| Housekeeping | `python -m omnifile.apps.scheduler.main [database_url]` — clean finished jobs, recover stuck ones | PostgreSQL |
| Streamlit demo | `pip install -e ".[demo]"` then `streamlit run e2e/app.py` | PostgreSQL |
| BEIR benchmark | `pip install -e ".[eval]"` then `python scripts/eval_beir.py run --dataset nfcorpus` | PostgreSQL |

`scripts/eval_beir.py` scores dense vs. sparse vs. hybrid retrieval against BEIR datasets with
real relevance judgments (nDCG@10, Recall@k, MRR, latency). Indexing and scoring are separate —
build an index once (`... index --dataset X`), score it many times (`... score --dataset X`). Each
dataset gets its own isolated database (`omnifile_beir_<dataset>`, auto-created). See
[`docs/retrieval.md`](docs/retrieval.md).

## Tests

```bash
pip install -e ".[dev]"
pytest                       # whole suite
pytest tests/unit            # unit tests only — no database required
pytest tests/integration     # end-to-end pipeline tests — needs PostgreSQL
```

DB-backed tests skip automatically when `METADATA_DATABASE_URL` is unset. Don't run the tests and
the BEIR benchmark at the same time — they share the database.

## Documentation

- [`docs/1.SYSTEM.md`](docs/1.SYSTEM.md) — high-level design · [`docs/2.DECISIONS.md`](docs/2.DECISIONS.md) — architectural decisions · [`docs/3.COMPONENTS.md`](docs/3.COMPONENTS.md) — subsystems · [`docs/indexing/`](docs/indexing/) — the indexing engine and pipeline stages.
- [`docs/retrieval.md`](docs/retrieval.md) — the retrieval layer, chunk store, and benchmark **as built**. [`docs/retrieval_design.md`](docs/retrieval_design.md) is the earlier design draft (see the banner at its top).
- [`docs/image_indexing.md`](docs/image_indexing.md) — how images (standalone or embedded in documents) are analysed by a VLM and indexed as searchable text, **as built**.
- [`omnifile/apps/api_cloud/HANDOFF.md`](omnifile/apps/api_cloud/HANDOFF.md) — the cloud backend: architecture, full setup (Google Cloud Console + PostgreSQL), environment variables, milestone log, known issues. Separate process, separate database, separate install extra (`pip install -e ".[cloud]"`) from everything above — desktop is unaffected by it. Architecture rationale: [`omnifile/apps/api_cloud/adr/`](omnifile/apps/api_cloud/adr/).
- [`omnifile/apps/ui`](omnifile/apps/ui) is the one frontend for **both** backends — a Settings-page toggle switches it between desktop's `apps/api` and cloud's `apps/api_cloud` (`pnpm dev`, `http://localhost:1420`). See the cloud `HANDOFF.md`'s Milestone 4 section for what that integration covers.
- **OmniFile is one product, not separate desktop/cloud/UI tracks.** [`docs/DESKTOP_CLOUD_INTEGRATION.md`](docs/DESKTOP_CLOUD_INTEGRATION.md) is the authoritative statement of that policy and what's actually shared vs. kept separate. [`docs/UI_ARCHITECTURE.md`](docs/UI_ARCHITECTURE.md), [`docs/CLOUD_ARCHITECTURE.md`](docs/CLOUD_ARCHITECTURE.md), and [`docs/SETTINGS_ARCHITECTURE.md`](docs/SETTINGS_ARCHITECTURE.md) cover the frontend, cloud backend, and the one Settings page that spans both, respectively. [`docs/DEVELOPMENT_WORKFLOW.md`](docs/DEVELOPMENT_WORKFLOW.md) covers running/testing/extending the whole stack day to day.
