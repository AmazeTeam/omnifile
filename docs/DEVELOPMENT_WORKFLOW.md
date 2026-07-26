# Development Workflow

How to actually work on OmniFile day to day — running it, testing it,
extending it, and the standing policies that keep desktop and cloud from
drifting back into separate tracks.

## Running the full stack locally

You need up to three processes, depending on what you're working on:

```bash
# Desktop backend (port 8000) -- needs METADATA_DATABASE_URL configured
python -m uvicorn omnifile.apps.api.main:app --reload

# Cloud backend (port 8001) -- needs CLOUD_DATABASE_URL, Google OAuth
# credentials, CLOUD_TOKEN_ENCRYPTION_KEY (see omnifile/apps/api_cloud/HANDOFF.md)
python -m uvicorn omnifile.apps.api_cloud.main:app --host localhost --port 8001

# The UI (port 1420) -- the one frontend for both
cd omnifile/apps/ui && pnpm dev
```

You don't need all three at once — the UI's Settings page lets you switch
between desktop and cloud mode at runtime, and each mode only needs its own
backend running. Desktop mode without the desktop backend, or cloud mode
without the cloud backend, shows a clean "Backend unavailable" state rather
than crashing — verify that's still true after any change to either
backend's `/health` endpoint or the frontend's health-check hook.

`.env` must live at the repository root of whichever checkout/worktree
you're actually running from — it does not carry across separate git
worktrees of the same repo. This has caused real confusion multiple times;
double-check `pwd` matches where you edited `.env` before assuming a
config value isn't loading.

## Which repo docs to read, and in what order

1. **`README.md`** (root) — the whole project's entry point, desktop setup.
2. **This `docs/` folder** — architecture, cross-cutting (this file and its
   siblings: `UI_ARCHITECTURE.md`, `CLOUD_ARCHITECTURE.md`,
   `DESKTOP_CLOUD_INTEGRATION.md`, `SETTINGS_ARCHITECTURE.md`), plus the
   pre-existing `1.SYSTEM.md`/`2.DECISIONS.md`/`3.COMPONENTS.md`/
   `indexing/` docs for the shared indexing core specifically.
3. **`omnifile/apps/api_cloud/HANDOFF.md`** — cloud's setup instructions,
   current state, and milestone-by-milestone history. The single most
   up-to-date file for "what's actually built in cloud right now."
4. **`omnifile/apps/api_cloud/adr/`** — why each major cloud architecture
   decision was made, with rejected alternatives.
5. **`omnifile/apps/ui/docs/`** — desktop UI's original scaffold decisions
   (visual design, Tauri specifics); `HANDOFF.md` there is superseded, see
   its banner.

## Testing conventions

**Python** (`pytest`, from repo root):
- `tests/unit/` — most tests. DB-backed ones (`test_cloud_*`, `test_drive_*`
  that touch Postgres, `test_metadata_storage.py`, etc.) self-skip when
  their required `*_DATABASE_URL` env var is unset — a plain `pytest`
  always passes on a machine with no database configured.
- Run the four `test_cloud_*.py`/`test_drive_*.py` files as **separate
  invocations**, not combined in one `pytest` command — combining them
  currently trips a native `pyarrow` access-violation under Python 3.14 in
  this environment (see `HANDOFF.md`'s Known Issues). Not a code bug.
- `tests/integration/` — real Postgres, full pipeline.

**Point the tests at a database this codebase owns.** The desktop schema
(`modules/shared/postgres_init.py`) is the only thing that should ever have
created the tables the tests write to. Pointing `METADATA_DATABASE_URL` at a
database some *other* implementation created produces a flood of failures
that look like code regressions but are not — the observed case was a
`omnifile_test` database carrying a multi-tenant schema (`tenant_id NOT
NULL` on `chunks`/`jobs`/`metadata`/`vectors`/…, plus `users`,
`user_settings`, `connector_sources`, `google_connections` tables). None of
those names exist anywhere in this repo, so every insert failed with
`NotNullViolation: null value in column "tenant_id"`. 45 failures, zero of
them real.

Sanity-check a database before trusting a red test run against it:
```bash
python -c "
from omnifile.config.env import load_local_env; load_local_env()
import os, psycopg
with psycopg.connect(os.environ['METADATA_DATABASE_URL']) as c, c.cursor() as cur:
    cur.execute(\"SELECT table_name FROM information_schema.tables WHERE table_schema='public' ORDER BY 1\")
    print([r[0] for r in cur.fetchall()])"
```
Anything beyond `chunks, chunks_buffer, extracted_images, jobs, metadata,
metadata_buffer, vector_buffer, vectors` means the database is not ours —
create a fresh one rather than adopting it (and don't drop the existing one;
it may be another branch's working data).

**Don't share a database between the test suite and a running backend.**
`tests/integration/` is not isolated from pre-existing rows: it passes on a
clean database and fails once one has been used for anything else. Observed
concretely — the full suite went 237 passed / 0 failed on a fresh database,
then 4 integration tests failed against that same database after a live
`apps/api` session left 100 `jobs` + 100 `metadata_buffer` rows behind. Each
failing test still passed *individually*; only running them against dirty
state broke them, which makes this look like a code regression when it
isn't. Either point live/manual runs at their own database, or truncate
before a suite run:

```bash
python -c "
from omnifile.config.env import load_local_env; load_local_env()
import os, psycopg
with psycopg.connect(os.environ['METADATA_DATABASE_URL'], autocommit=True) as c, c.cursor() as cur:
    cur.execute('TRUNCATE jobs, metadata_buffer, chunks_buffer, vector_buffer, metadata, chunks, vectors, extracted_images CASCADE')"
```

(Fixing the tests to set up and tear down their own state properly would be
the real solution; this is the workaround until then.)

**Frontend** (`pnpm`, from `omnifile/apps/ui`):
`pnpm build && pnpm lint && pnpm test` before considering any UI change
done. `pnpm format:check` currently has pre-existing repo-wide drift (see
`UI_ARCHITECTURE.md`) — don't treat its output as a signal for your change
specifically unless you touched files it flags that you actually edited.

**Both backends' import isolation** — run after any change touching either
`apps/api` or `apps/api_cloud`:
```bash
python -c "import omnifile.apps.api.main as m; import sys; print('api_cloud loaded:', any('api_cloud' in mod for mod in sys.modules))"
```
Must print `False`. This is not optional — it's the enforcement mechanism
for the isolation invariants in `DESKTOP_CLOUD_INTEGRATION.md`.

## Before adding a new feature

1. Decide desktop-only, cloud-only, or shared — use
   `DESKTOP_CLOUD_INTEGRATION.md`'s decision framework.
2. If shared: does it belong in `modules/` (pure business logic, must stay
   platform-agnostic), `apps/api_shared/` (identical API wire-contracts), or
   `apps/ui` (the UI is always shared; gate mode-specific parts, don't fork
   the whole page)?
3. If it needs a new backend route: mirror the existing pattern in the
   relevant `apps/api(_cloud)/routes/` file rather than inventing a new
   response-shape convention.
4. Implement, test both modes if the change could affect both, update the
   relevant `docs/` file if the architecture changed, update
   `omnifile/apps/api_cloud/HANDOFF.md`'s milestone log if you completed a
   cloud milestone.

## Documentation-freshness policy

After every milestone (cloud or otherwise): update `README.md`, the
relevant `HANDOFF.md`, and any `docs/*.md` file whose content the change
actually affects — so that a new developer can clone the repo and, using
only the docs, understand current state and continue without needing this
conversation history. Concretely check for: exact setup/run/test commands
still being accurate; every required env var documented; known
limitations/gotchas from live debugging written down (these are exactly
the kind of thing that stays chat-only if not deliberately captured); next
steps stated plainly. Prefer updating an existing doc in place over
creating a new dated snapshot — one current source per topic, not a trail
of history.

## Git workflow

- Local commits at logical checkpoints (a completed milestone, a
  significant fix) are fine to make directly — clear commit messages,
  reviewable diffs.
- **Never** push, force-push, merge, rebase, or otherwise touch remote
  state or rewrite history without being explicitly asked — that stays the
  repository owner's call, always.
- Do not `git merge` the sibling branch (`feature/omnifile-v1-ui`) or any
  other branch wholesale — see `DESKTOP_CLOUD_INTEGRATION.md`'s note on
  deliberate, reviewed porting instead.

## Secrets

Never commit real credentials. `.env` is gitignored; `.env.example`
documents every variable's name and purpose with no real values. If a
secret is ever accidentally pasted into a chat/log, rotate it — don't just
remove it from the transcript, since a transcript isn't a secure store
either.

## Startup noise that's expected, not a problem

Two things print on every `apps/api`/`apps/worker` startup that look like
they need fixing and don't:

- **`Warning: You are sending unauthenticated requests to the HF Hub. ...`**
  — printed by `hf_xet` (Hugging Face's accelerated download backend,
  pulled in transitively by `sentence-transformers`), not by any OmniFile
  code. `LocalEmbeddingService`
  (`modules/embedding/infrastructure/local_embedding.py`) just calls
  `SentenceTransformer(model_name)` with no `HF_TOKEN`/auth configured
  anywhere in this repo -- that's the intended default, not an oversight.
  The embedding model (`sentence-transformers/all-MiniLM-L6-v2`) and the
  reranker (`cross-encoder/ms-marco-MiniLM-L-6-v2`) are both public models
  needing no auth to use.
  - **`HF_TOKEN` is optional**, not expected for normal desktop dev.
    It only raises the anonymous rate limit on Hub API calls -- worth
    setting (any free Hugging Face account token) if you're restarting the
    backend often enough on a fresh cache to actually hit that limit; skip
    it otherwise.
  - The warning fires even when the model is **already cached locally**
    (`~/.cache/huggingface/hub/`) and no re-download happens -- `hf_xet`
    still does a lightweight Hub check on load, which is what the "Loading
    weights: 100%" line right after it is timing, not a fresh download.
    If you want to skip that check entirely once your models are cached
    (faster startup, works fully offline, but the *first* run on a machine
    with nothing cached yet will fail), set `HF_HUB_OFFLINE=1` in `.env`.
    Not the default, since it would break first-time setup.
- **`GET / HTTP/1.1 404` / `GET /favicon.ico HTTP/1.1 404`** — expected.
  `apps/api/main.py` registers exactly one top-level route, `GET /health`;
  there is no `/` page or favicon to serve (see `main.py`). These are just
  a browser's own auto-requests when you open the API's origin directly,
  not the frontend, which never requests either path.
