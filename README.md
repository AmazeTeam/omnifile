# OmniFile

OmniFile turns unstructured files into searchable knowledge. It indexes documents
through a concurrent pipeline (discovery → extraction → chunking → embedding →
persistence), stores metadata in PostgreSQL and vector embeddings in a FAISS index,
and exposes semantic search over the result.

---

## Prerequisites

- **Python 3.10+**
- **PostgreSQL** — only needed to run the full pipeline and the database-backed
  tests. The rest of the test suite runs without it.

---

## Installation

Create and activate a virtual environment, then install the project (editable)
with its development tools:

```bash
# 1. create a virtual environment
python -m venv .venv

# 2. activate it
source .venv/bin/activate          # bash / zsh (macOS / Linux)
.\.venv\Scripts\Activate.ps1       # Windows PowerShell

# 3. install runtime + dev dependencies
pip install -e ".[dev]"
```

> Always run `python` / `pytest` through the virtual environment. If you see
> `ModuleNotFoundError` for `sentence_transformers`, `faiss`, etc., you're almost
> certainly using a different interpreter than the one in `.venv`. Check with
> `python -c "import sys; print(sys.executable)"`.

Runtime-only install (no test tools): `pip install -e .`

---

## Configuration (`.env`)

Permanent metadata is stored in PostgreSQL. **No credentials live in source** — the
connection string is read from a local, gitignored `.env` file.

```bash
# 1. create an empty database (the schema is created automatically on first connect)
createdb omnifile_test

# 2. copy the template and fill in your real connection string
cp .env.example .env               # bash / zsh
Copy-Item .env.example .env        # Windows PowerShell
```

Then edit `.env`:

```dotenv
METADATA_DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/omnifile_test
```

Every entry point — the worker CLI, the scheduler CLI, `scripts/real_e2e.py`, and
the test suite — loads this `.env` automatically, so you only set it once. An
already-exported `METADATA_DATABASE_URL` takes precedence over the file, so you can
still override it per-session:

```bash
export METADATA_DATABASE_URL="postgresql://USER:PASSWORD@localhost:5432/omnifile_test"   # bash / zsh
$env:METADATA_DATABASE_URL = "postgresql://USER:PASSWORD@localhost:5432/omnifile_test"   # PowerShell
```

If neither `.env` nor the environment defines it, the database-backed tests skip
themselves — so a plain `pytest` still passes without a database.

---

## Usage

### Index a folder

Runs the full indexing pipeline over a folder (discovery through persistence) using
real, concurrent worker threads. Requires `METADATA_DATABASE_URL` (from `.env`).

```bash
python -m omnifile.apps.worker.main <folder-to-index>
python -m omnifile.apps.worker.main <folder-to-index> --no-recursive   # top level only
```

### Run maintenance (housekeeping)

A separate long-running process that periodically cleans finished jobs from the
buffers and recovers stuck / failed jobs. Point it at the same buffers database the
worker uses:

```bash
python -m omnifile.apps.scheduler.main [buffers_db_path]
```

### See the whole pipeline run end to end

A no-mocks demo script: it creates sample files, runs the real pipeline, and prints
the state of every store (jobs buffer, PostgreSQL, FAISS) plus a live semantic
search, then runs housekeeping cleanup.

```bash
python scripts/real_e2e.py                 # uses generated sample files
python scripts/real_e2e.py <your-folder>   # or index your own folder
```

> Note: this demo **drops and recreates** the `metadata` table in the database it
> points at, so keep `.env` aimed at a throwaway database (e.g. `omnifile_test`).

---

## Running the tests

```bash
pytest              # whole suite
pytest -q           # quiet summary
pytest tests/unit   # unit tests only
```

Tests that need PostgreSQL are **skipped automatically** when
`METADATA_DATABASE_URL` is not configured, so a plain `pytest` passes without a
database. With `.env` set (and PostgreSQL running), the real end-to-end pipeline
tests run against your instance.

---

## Documentation

The `docs/` folder is the source of truth for the architecture: `docs/1.SYSTEM.md`
for the high-level design, `docs/2.DECISIONS.md` for the architectural decisions,
`docs/3.COMPONENTS.md` for the subsystems, and `docs/indexing/` for the indexing
engine and pipeline stages.
