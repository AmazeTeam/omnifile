# Running OmniFile's backing services in Docker

Containerises **PostgreSQL (with pgvector)** and, optionally, **Ollama**. The
FastAPI backend and the Tauri desktop app keep running **natively on the host**.

## Why the API is not containerised

OmniFile is a local-first file indexer. `POST /index` receives a path from the
OS file picker (`D:\Docs\reports`) and walks it directly. Three things break if
that runs in a container:

1. **Indexing** — the container has no such path, so `Add folder` fails.
2. **Open / Reveal file** — paths stored during indexing would be *container*
   paths, which the host desktop app cannot open.
3. **Image thumbnails** — the judging and search views resolve
   `data/images/<job>/<n>.png` through Tauri's asset protocol; a container path
   is unreadable there.

Making it work needs a fixed, bind-mounted documents root plus bidirectional
host↔container path translation — which turns "index anything on your disk"
into "index the one folder you configured". That is a product decision, not a
packaging one, so the API stays native.

The backing services have no tie to the host filesystem, and they are the
genuinely fiddly part of setup (a PostgreSQL install with pgvector available),
so containerising them is all upside.

---

## Quick start

```bash
docker compose up -d --wait      # PostgreSQL, waits until it is actually ready
```

Then, on the host, exactly as before:

```bash
python -m uvicorn omnifile.apps.api.main:app --port 8000
cd omnifile/apps/ui && pnpm tauri dev
```

**No configuration change is required.** The compose defaults
(`postgres` / `123` / `omnifile_test` on `5432`) match the repo's existing
`.env`, so `METADATA_DATABASE_URL=postgresql://postgres:123@localhost:5432/omnifile_test`
keeps working as-is.

### Optional services

```bash
docker compose --profile ollama up -d    # local LLM/VLM on :11434
docker compose --profile tools up -d     # Adminer DB browser on :8081
```

Ollama publishes `11434`, which is already what `GenerationConfig.for_ollama()`
and `ImageAnalysisConfig.for_ollama()` default to — switching provider in
Settings needs no extra configuration. Pull a model first:

```bash
docker compose exec ollama ollama pull llama3.1
docker compose exec ollama ollama pull qwen2.5vl        # vision, for image analysis
docker compose exec ollama ollama pull nomic-embed-text # embeddings
```

Embeddings need their own explicit switch, separate from LLM/VLM: Settings'
Embedding card (provider: Ollama, model e.g. `nomic-embed-text`) refuses the
change with a 409 unless the index is currently empty — it invalidates every
existing vector (a fixed pgvector column width), so this is a deliberate
guard, not a bug. Remove all indexed folders first if you need to switch on
an existing index.

#### Proving it's actually offline

Automated tests (`tests/integration/test_offline_ollama.py`) block every
non-local socket connect at the OS layer and run a real embed round-trip
against a real local Ollama server — the strongest proof a test process can
give, but a socket patch inside that process still can't rule out the OS
network stack itself being reachable. The one thing that actually proves
"fully offline" the way a user would experience it is a real disconnect:

1. With networking still on, pull every model you intend to use (LLM, VLM,
   embedding) via the commands above.
2. In Settings, switch **Provider** to Ollama for LLM and VLM, and switch
   **Embedding**'s provider to Ollama too (only possible against an empty
   index — see above).
3. Physically disconnect the host's network (Wi-Fi off / cable unplugged /
   airplane mode) — not just closing the app.
4. Restart the backend (VLM's provider change only takes effect on the next
   start; LLM/embedding are already live).
5. Add a folder, let it index, then run a real Search and a real Ask.
6. Confirm both succeed, and check the backend log for the *absence* of any
   attempt to reach `api.groq.com` or `huggingface.co` — a failed DNS lookup
   or connection-refused entry for either would mean something still tried
   to leave the machine.

### NVIDIA GPU (Ollama only)

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile ollama up -d
```

Needs the NVIDIA Container Toolkit (Linux natively; Windows via WSL2).
**macOS cannot pass a GPU to a container** — Ollama there is CPU-only, which is
a good reason to run it natively on a Mac instead.

This accelerates *Ollama* only. OmniFile's own embedding model runs inside the
natively-hosted API, so it uses the host GPU directly whenever you have a CUDA
build of torch installed — unaffected by any of this.

---

## ⚠️ If you already have PostgreSQL on 5432

This is the common case on a machine that has been running OmniFile natively,
and it has two distinct consequences.

**The port is taken.** `docker compose up` will fail to bind 5432. Two ways out.

*Either* stop the native server, so the container can use 5432 and `.env` needs
no change at all:

```powershell
# Windows — needs an Administrator PowerShell
Stop-Service postgresql-x64-17
Set-Service  postgresql-x64-17 -StartupType Manual   # stop it coming back on boot
```
```bash
# macOS / Linux
brew services stop postgresql@17      # or: sudo systemctl stop postgresql
```

*Or* leave it running and move the container to another port:

```bash
# .env
OMNIFILE_POSTGRES_PORT=5433
METADATA_DATABASE_URL=postgresql://postgres:123@localhost:5433/omnifile_test
```

Both work. The second is useful while migrating, since it lets you read from the
old server and write to the new one at the same time.

**The container starts empty.** It is a *different* server, so anything you have
already indexed lives in the native one and will look like it vanished. Either
re-index, or copy the data across:

```bash
# 1. dump from the native server (adjust the port if you moved things)
pg_dump -h localhost -p 5432 -U postgres omnifile_test > omnifile_test.sql

# 2. load into the container
docker compose exec -T postgres psql -U postgres -d omnifile_test < omnifile_test.sql
```

The dump includes the `vector` columns; the target database needs the extension,
which the API creates on first connect — so start the API once against the
container before restoring, or run
`docker compose exec postgres psql -U postgres -d omnifile_test -c 'CREATE EXTENSION IF NOT EXISTS vector;'`.

Per-dataset benchmark databases (`omnifile_beir_*`, `omnifile_eval_*`) are
separate and are recreated on demand; they are not worth migrating.

---

## What lives where

| State | Where | Why |
|---|---|---|
| Database | `pgdata` named volume | opaque binary state Docker should own |
| Ollama models | `ollama` named volume | multi-GB blobs |
| `data/images` (VLM scratch) | **host**, repo-relative | written and purged by the natively-run API and scheduler |
| `data/beir`, `benchmarks/` | **host**, repo-relative | human-inspected; the evaluation UI reads them |
| Hugging Face model cache | **host** (`~/.cache/huggingface`) | the API runs natively, so it uses your normal cache |

Because the API is native, nothing it writes needs a bind mount — it already
writes to the repo working directory, exactly as it does today.

To wipe the database and start clean:

```bash
docker compose down -v      # -v also removes pgdata and ollama volumes
```

---

## Scheduler

The housekeeping scheduler (`python -m omnifile.apps.scheduler.main`) is **not**
containerised, for the same reason as the API: it purges the scratch image
directory that the natively-run API writes to, so both must see the same
filesystem. Run it on the host when you want it:

```bash
python -m omnifile.apps.scheduler.main
```

It is optional for normal use — `TextIndexingEngine.start()` already reclaims
stuck jobs itself on startup (see `docs/indexing/engine/housekeeping.md`), so
the scheduler only matters for buffer cleanup and retry backoff over long runs.

---

## Cross-platform notes

- **Windows** — use the WSL2 backend. Docker Desktop must be running before
  `docker compose up`. Named volumes (used here) avoid the bind-mount
  performance problems entirely.
- **macOS** — works as-is; no GPU passthrough (see above).
- **Linux** — works as-is. Nothing here bind-mounts host paths, so there are no
  container-writes-root-owned-files problems.

---

## Health and startup order

`postgres` has a `pg_isready` healthcheck, so `docker compose up -d --wait`
returns only once the server actually accepts connections — start the API
straight afterwards without a sleep. `adminer` additionally declares
`depends_on: postgres: condition: service_healthy`.

The API itself loads the embedding model at startup and takes tens of seconds
before `/health` answers; that is host-side behaviour and unrelated to Docker.

---

## Deferred: containerising the API

If the constraint ever becomes acceptable — indexing limited to one configured,
bind-mounted documents root — the remaining work is:

1. A multi-stage `Dockerfile` (torch makes the image 3–5 GB; cache the HF models
   in a volume or bake them in at build time).
2. `OMNIFILE_DATA_DIR` so `data/images`, `data/beir` and `data/benchmark_results`
   stop being CWD-relative constants shared by API and scheduler.
3. Env-driven CORS origins — `_DEV_ORIGINS` in `apps/api/main.py` is a hardcoded
   allowlist.
4. Bidirectional host↔container path translation on index, search results and
   citations.
5. `load_local_env()` uses `override=True`, so a mounted `.env` beats injected
   environment variables — its own docstring warns against shipping one.

None of that is needed for the setup above.
