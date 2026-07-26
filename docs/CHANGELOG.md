# Changelog

Running record of functional and architectural changes on this branch, kept
in sync with the code. Newest first. Each entry gives the symptom/ask, root
cause where one was found, the fix, and how it was verified — see the linked
commit for the full diff and reasoning.

---

## Home page: restyled to match the approved reference design

Visual/structural pass only — no functional, routing, or data changes to
the Home page added previously; every value it shows still comes from the
same real state (Library's `sources`, `/settings`, the shared ask/search
session stores).

- Hero: OmniFile's icon mark (added to `assets/branding`, previously
  unused anywhere) above "Your knowledge, **one question away**" (second
  clause in the brand primary color) and the approved subtitle copy. Search
  box restyled to match the reference's rounder, taller, higher-shadow
  language.
- Added the reference's two "Search"/"Ask" quick-action cards below the
  input. Real navigation, not decorative — clicking either also syncs the
  hero's launch mode so the input matches whichever screen you land on.
- `StatCard` reworked to match the reference's 4-card layout precisely,
  including its own inconsistency: a colored status dot on 3 of 4 cards
  (Library, Last synced, System) but a plain caption on Documents. Split
  the previous single `detail` prop into `caption` (plain) and `status`
  (dot + tone) so that distinction is explicit in the component's API.
- Sidebar restructured: Settings moved below a divider under the primary
  nav group, alongside a new "Help & Support" row and a branding footer
  ("OmniFile" / "Your knowledge, one question away.") matching the
  reference layout. Help & Support is deliberately **not** a link or
  button — no route/destination exists for it yet, and rendering it as
  clickable would imply functionality that isn't there. Confirmed this
  choice with the user before implementing rather than guessing.

**Verified:** tsc clean, lint 0 errors, production build clean (icon mark
bundles correctly). Exercised live — heading/subtitle render verbatim, all
4 stat cards show correct values and phrasing against seeded Library data,
sidebar shows the primary/secondary nav split with the branding footer,
and the Search quick-action card navigates to the real Search screen via
the same shared query store as before this pass.

Commit: `1898d06`

---

## Cloud/Drive: two bugs found during a desktop/cloud feature-parity pass

**Context:** a verification pass checked whether the cloud (Google Drive)
backend has kept up with recent shared-core work, specifically VLM image
indexing (Milestone 7/8). It reuses the desktop app's indexing engine
unchanged, so the question was whether anything Drive-specific silently
excluded images.

**1. Standalone images were never downloaded from Drive, so they were never
VLM-indexed.** `apps/api_cloud/drive_client.py`'s `SUPPORTED_EXTENSIONS`
(`.pdf .docx .ppt .pptx .txt .md .csv`) predates VLM image indexing (written
in Milestone 3, images landed in Milestone 7) and was never revisited —
`drive_ingest.py` silently skipped every `.jpg/.png/...` file in a connected
folder before it ever reached the shared pipeline. Embedded images inside a
downloaded PDF/PPTX were unaffected (the shared extractor pulls those out
regardless of the top-level whitelist) — only Drive files that are images in
their own right were missed.

**Fix:** added the same image extensions desktop's own discoverer whitelist
uses (`modules/discoverer/infrastructure/discoverer.py`:
`.jpg .jpeg .png .gif .bmp .webp .tiff`) to `SUPPORTED_EXTENSIONS`, and
corrected `ingest_drive_folder`'s docstring, which described images as
unsupported.

**Verified:** `tests/unit/test_drive_ingest.py::test_ingest_skips_unsupported_files`
was asserting `.jpg` gets skipped — that premise is now wrong by design, so
its fixture was changed to a genuinely unsupported extension (`.zip`); added
`test_ingest_downloads_standalone_images` asserting `.jpg`/`.png` are
downloaded unchanged. Full end-to-end proof (a Drive-hosted image found by
Search, cited by Ask) needs a live Google account and is listed under manual
verification, not run here.

**2. `/index` leaked a temp directory on every call.** `routes/index.py`
downloads each Drive folder into `tempfile.mkdtemp(prefix="omnifile_drive_")`
before indexing, but nothing ever deleted it — every re-index (a user syncing
their Drive folder repeatedly) left another directory behind for the life of
the process.

**Fix:** `TenantServices` gained `last_drive_temp_dir` (set after each
successful download); `start_index` now removes the *previous* run's
directory — safe because `indexing_engine.stop()` (called immediately
before) joins every worker thread first, so nothing can still be reading
from it — before creating the new one. This bounds the leak to at most one
directory per tenant at a time instead of unbounded growth; the very last
directory before a process shuts down is still not cleaned up, a much
smaller residual issue than before, called out below rather than solved with
a bigger shutdown-hook change out of scope for a bug-fix pass.

**Verified:** `pytest tests/unit/test_drive_client.py tests/unit/test_drive_ingest.py`
(24 passed); import isolation re-checked (`omnifile.apps.api_cloud.routes.index`,
`.tenant_services`, `.drive_client`, `.drive_ingest` all import cleanly). Not
live-verified against a real multi-run Drive session in this environment (no
`CLOUD_DATABASE_URL`/Google credentials configured here) — see manual test
plan.

---

## Home page (new feature)

**What:** a new default landing route (`/home`) replacing the previous
redirect-straight-to-Search behavior. One Ask/Search launcher up top, a
knowledge-base status grid below.

**Every element reads from state that already exists elsewhere** — this
was designed by first listing what's real (Library's persisted `sources`
store, `/settings`, backend health, the shared ask/search session stores)
and cutting anything that wasn't:
- **Launcher:** one input with an Ask/Search mode toggle. Ask mode calls
  the exact `useAsk().submit()` the Ask page's own composer calls; Search
  mode writes into the same shared `search-store` query. Landing on
  `/ask`/`/search` afterward shows the real result already in progress —
  not a second, disconnected submission.
- **Status grid (desktop):** Libraries, Documents, Last synced, System
  status — each computed from `useLibrary()`'s `sources` (the identical
  store Library's own screen renders) and the real `/settings` response.
  Zero libraries → an honest empty state with the real Add Folder action,
  not four zero-value cards.
- **Cloud mode:** a simpler two-card variant from `useCloudIndex`/
  `useDriveConnection`, mirroring `CloudIndexPanel`'s own data.
- **Deliberately not included:** "recently opened documents" and "recent
  searches" — neither is tracked or persisted anywhere in the app today,
  so either would have been fabricated content. Added when real tracking
  exists, not before.

Extracted `LibrarySourceRow`'s local relative-time formatter into
`lib/utils.ts` (`formatRelativeTime`) so Home's "Last synced" card and
Library's own rows can't drift in phrasing.

**Verified live:** tsc clean, lint 0 errors, production build clean.
Exercised through the real running UI — Ask and Search launches both
navigate and show the real result via the shared session stores; clicking
the Libraries card lands on Library showing the identical source list Home
computed its numbers from; the zero-libraries empty state renders with no
fabricated stats.

Commit: `656e61a`

---

## Library: Organization view (new feature)

**What:** Library's toolbar gained a **List / Organization** toggle. The
Organization view shows an expandable semantic tree of AI-proposed file
clusters (name, one-line rationale, member files), generated on demand by an
**Analyze Organization** button. Clicking a file opens it exactly like List
view. Nothing on disk moves — this is a read-only clustering view.

**Why this shape:** the existing LangGraph organization agent
(`modules/agentic/`) already had a full plan → approve → execute → undo
workflow for actually reorganizing files, with `agent.plan()` producing a
`Plan.scheme: list[SchemeFolder]` — proposed clusters over the *real,
currently-valid* file paths, before any move happens. The Organization view
calls only `plan()`, never `execute()`/`undo()`, so it's a strict view over
the existing agent output rather than a new organizing mechanism.

**API:** new `POST /organize` (`apps/api/routes/organize.py`) — request
`{"path": string}`, response `{"folders": [{"name", "rationale", "files":
[{"path","name"}]}], "warnings": [string]}`. Builds a fresh
`OrganizationAgent` per call (no server-side session state) and returns
`plan.scheme` directly.

**UI:** `OrganizationTree.tsx` (new) reuses the same disclosure pattern
already used for Library's failed-files list — chevron rotate + conditional
render — rather than introducing a tree component. The List/Organization
toggle uses the existing `Tabs` primitive (`components/ui/tabs.tsx`), unused
elsewhere until now. `real-organize.ts` (new) is the API client, following
the same `asJson`/error-shape convention as `real-library.ts`.

Since Library can have multiple Sources (folders) and the agent operates on
one folder at a time, Analyze Organization calls `/organize` once per
current Source and concatenates the resulting cluster lists — no
cross-source merge logic; a cluster name that happens to repeat across two
Sources just renders as two separate tree nodes.

---

## Open File: fixed "Not allowed to open path"

**Symptom:** every Open action failed with `Not allowed to open path:
<path>`, for every file type.

**Root cause** (from `tauri-plugin-opener`'s own source, not inferred):
`opener:allow-open-path` grants permission to *call* `open_path`, but its
own permission description says *"without any pre-configured scope"* — the
command then checks the requested path against an allow/deny scope built
from the capability's own config, and with no scope entries that check
denies every path.

**Fix:** `src-tauri/capabilities/default.json` now grants
`opener:allow-open-path` with an explicit `{"path": "**"}` scope. Left
unrestricted deliberately: the folder picker (`dialog:allow-open`) already
lets a user select any folder on disk, so scoping Open to a fixed prefix
would be inconsistent with what Library can already index.
`reveal_item_in_dir` performs no scope check at all in the plugin's own
command body, so it's left as a bare permission string.

**Verified:** the capability is valid per the plugin's own ACL schema
(`cargo build` regenerates and validates the resolved ACL at build time; a
malformed scope fails the build) — rebuilt clean. Launching an OS default
application isn't observable by anything available in this environment, so
this one still needs a manual click to confirm end to end for each file
type (PDF, Office, image, text).

Commit: `598b226`

---

## Desktop Search/Ask: fixed "Failed to fetch"

This took several wrong turns before landing on the real cause; documented
in full because two prior commits address real (but not *this*) problems.

**Symptom:** Search and Ask failed with a bare `Failed to fetch` in the
native Tauri app, while `curl` against the same endpoints succeeded.

**Root cause, confirmed by an A/B test in one browser** (same origin, same
backend, same moment): the shared `real-search.ts` / `real-ask.ts` sent
`fetch(..., { credentials: "include" })` unconditionally. Only **cloud**
mode needs that — `apps/api_cloud` sets `allow_credentials=True` for its
session cookie. **Desktop**'s `apps/api` deliberately does not, having no
cookies or session at all. Per the CORS spec, a response is rejected
whenever the request's credentials mode is `"include"` and
`Access-Control-Allow-Credentials` isn't `"true"` — regardless of whether
any cookie exists — so every desktop call was blocked: Search on the
response, Ask at the preflight. A stale comment in `real-search.ts` had
claimed `"include"` was *"a harmless no-op against desktop's cookie-less
apps/api"*; that was the bug.

**Fix:** `backend-mode.ts` gained `getFetchCredentials()`, mirroring
`getApiBaseUrl()` — `"include"` in cloud mode, `"same-origin"` in desktop
mode. `real-search.ts` and `real-ask.ts` now call it instead of hardcoding
`"include"`. `apps/api` was **not** changed to add `allow_credentials=True`
— that would enable credentialed CORS to accommodate a client that
shouldn't be requesting credentials in the first place.

**Verified:**
- Server-side: `/ask`'s preflight returns 200 with `access-control-allow-origin`
  but no `access-control-allow-credentials` header at all, matching the
  browser's reported `''` value.
- A/B, same browser/origin/backend/moment: `credentials:"include"` → `ERR
  Failed to fetch`; `credentials:"same-origin"` → `HTTP 200`, streaming.
- Real UI: Search `BLUE ORBIT` → returns `test.txt`; Ask "What is the
  OmniFile verification phrase?" → *"The OmniFile verification phrase is
  BLUE ORBIT 2468 [1]"*, citing `test.txt`.

Commit: `9920231`

**Two earlier commits in this investigation, kept but not the actual fix
for this symptom:**
- `afb0313` — added `http://tauri.localhost` (Tauri v2's Windows/Linux
  webview origin) to the CORS allowlist, which only had the macOS
  `tauri://localhost` form. Correct for a **production build**, but
  `pnpm tauri dev` serves the page from Vite at `http://localhost:1420`
  (already allowlisted), so it wasn't in play for the symptom being chased.
- `dcdfd0b` — added `http://127.0.0.1:*` to `tauri.conf.json`'s CSP
  `connect-src` (it only had `http://localhost:*`, and CSP matches
  host-sources literally, so `127.0.0.1` was blocked). Same caveat: Tauri
  does not inject that CSP into Vite-served dev-mode responses, so this is
  a production-build fix, not what was breaking dev-mode Search/Ask.

Both remain in place since they're independently correct for a packaged
build; neither should be reverted.

---

## Cancel-and-remove: pending state while it drains

**Symptom:** confirming "Cancel indexing and remove" closed the dialog
immediately, then the row sat there for tens of seconds (waiting on
`engine.stop()` draining in-flight VLM calls) looking frozen.

**Fix:** `RemoveFolderDialog` now stays open in a busy state — spinner,
"Cancelling indexing…"/"Removing…", both dialog buttons and the row's own
sync/remove actions disabled, close-X and Esc/overlay dismissal suppressed
— closing only on success. `useLibrary.removeFolder` now returns a
`boolean` instead of swallowing the outcome, so a failed removal keeps the
dialog open and retryable rather than closing as if the folder were gone.

**Verified:** pending state observed live in the Desktop UI (DELETE
request held open deliberately to make the transient state observable);
lint 0 errors, build clean, 249 backend tests passing on a clean database.

Commit: `c01f0b9`

---

## Delete-during-indexing FK race + VLM retry amplification

Two runtime bugs found only by driving the real Desktop UI against real
Groq and PostgreSQL — neither was caught by the test suite.

### 1. `chunks_buffer_job_id_fkey` violation on delete

**Symptom:** removing a Library source while its image worker was still
processing raised `IntegrityError: Key (job_id) is not present in table
jobs` — the delete removed the parent job row while a worker thread was
still mid-write against that same `job_id`.

**Fix — API change:** `DELETE /index` now refuses (409, unchanged default
behavior) when anything under the path is non-terminal, **or** accepts
`?cancel=true` to stop the run first. `RemoveResult` gained a `cancelled:
boolean` field.

Cancellation is a genuine drain, not a flag: `engine.stop()` →
`WorkerOrchestrator.stop()` sets a stop event and **joins every worker
thread**; a thread only re-checks that event *between* `run_once()` calls,
so `join()` blocks until whatever call is currently in flight (e.g. a live
VLM request) actually returns. By the time `stop()` returns, nothing is
claimed and nothing is writing, so the deletion that follows — which
re-queries job state fresh — is race-free. Stopping the whole engine is
correctly scoped: this backend only ever runs one indexing pass at a time
(Library's queue lives on the frontend), so there is no other run to
disturb.

The frontend now **always** sends `cancel=true` (the removal dialog is
already an explicit destructive confirmation) rather than gating it on a
source's `health === "indexing"` — that value is derived from the backend's
*global* `has_active_jobs()`, not scoped to one path, so it can read
"up-to-date" while a specific folder still has queued jobs. Gating on it
was a real, observed bug: cancellation silently didn't fire when it should
have.

**Verified:** reproduced the exact pre-fix state live (8 image jobs under
one folder, 2 genuinely `analyzing_image` — workers mid-VLM-call, 6
queued). `DELETE` without `cancel` → 409, indexing continues. `DELETE` with
`cancel=true` → all 8 jobs gone. Through the real UI: clicked ✕ on an
indexing source, confirmed the dialog, row disappeared. **Zero**
`chunks_buffer_job_id_fkey` violations and **zero** orphaned `chunks_buffer`
rows across the whole verification session.

### 2. VLM retry amplification (Groq rate limits / structured-output failures)

**Symptom:** image indexing frequently hit Groq TPM limits and sometimes
failed with `json_validate_failed` or "max completion tokens reached before
generating a valid document".

**Root cause:** one flat linear backoff was the wrong response to both real
failure modes, and the existing two-layer retry (3 inline VLM retries × up
to 4 job-level housekeeping retries) multiplied it — up to 12 calls per
image, itself worsening the rate-limit pressure being reported.

**Fix — config/behavior change:**
`modules/image_analysis/infrastructure/openai_vlm.py` now classifies each
failure and reacts differently:
- **Truncated structured output** (`json_validate_failed`, "max completion
  tokens…") isn't transient — retrying at the same token budget reproduces
  the identical failure. The retry now escalates `max_tokens` (doubling,
  capped at 8192) instead of just waiting. Default `max_tokens` raised
  1024 → 2048 (`config/image_analysis.py`) since a dense screenshot/table
  genuinely needs more than 1024 tokens of verbatim transcription.
- **Rate limits** honor the API's own `Retry-After` header when present,
  else exponential (not linear) backoff.
- **Long rate limits fail fast instead of sleeping.** Found live: a Groq
  key hit its tokens-per-**day** limit and the API said "try again in
  33m17s". Honoring that literally would have slept a worker thread for 33
  minutes — worse than the original bug, since the image workers are a
  small fixed pool and one stalled thread blocks every image behind it.
  Past `_MAX_INLINE_RETRY_WAIT_S` (60s), the inline retry gives up
  immediately and lets the job-level housekeeping retry — the layer
  actually built for slow recovery — handle it.

**Terminal-state audit** (confirmed by reading the code, not assumed):
failed VLM work does reach a terminal state.
`HousekeepingWorker._handle_failed` stops requeuing once `retry_count >=
policy.max_retries` (3 for `ERR_IMAGE_ANALYSIS_FAILED`). Embedded-image
rows are marked terminally FAILED immediately and are never
housekeeping-requeued (re-running one after its parent left the barrier
would break the atomic-store guarantee). Nothing is reclaimed indefinitely.

**Verified:** 26 tests in `tests/unit/test_image_analysis.py` (6 new,
covering classification, `Retry-After` handling, the exponential cap, the
fail-fast path, and token escalation) all pass. The classifier was also
observed working against a real 429 in a live backend log: `VLM call failed
for notice_0.png (key ...IQEn, attempt 1/3, rate_limit)`.

Commit: `2c6f659`

---

## Merge + full local verification (`origin/main` consolidation)

**What:** merged `origin/main` (VLM image indexing, LangGraph organization
agent, cross-encoder reranker, RAGAS eval, structure-aware chunking,
housekeeping resume — ~85 files) into this branch's cloud/UI consolidation
work. Resolved 5 real conflicts by keeping this branch's architecture while
adopting `origin/main`'s genuine behavioral fixes (notably: search's
`top_k` now correctly falls back to the live, Settings-editable default
instead of a value hardcoded and disconnected from Settings).

**Two real code defects found during verification, fixed:**
- `langgraph` was imported by `modules/agentic/application/organization_graph.py`
  but never declared as a dependency anywhere in `pyproject.toml` — added a
  new `agentic` extra.
- The same file called `app.get_graph().draw_mermaid_png()` on every
  `OrganizationAgent` construction (including every test). langgraph
  defaults that to `MermaidDrawMethod.API`, which **POSTs the internal
  workflow structure to the third-party mermaid.ink service** — an
  outbound network call, on every construction, that also discloses the
  workflow shape externally, plus an unconditional file write and a
  `print()` from library code. Removed; the rendered diagram stays
  committed at `assets/workflow.png`, regenerated deliberately if the graph
  changes.

**Stale documentation corrected** (checked against code first, not
assumed): `docs/agentic/organization_agent_plan.md` and
`organization_agent_interfaces.md` both claimed *"Plan only — nothing
implemented"* while the entire module exists and is tested.
`docs/retrieval_design.md` §2.3's "Not implemented" list is a historical
snapshot that now reads as false for most of what it lists — given an
inline stale-warning rather than rewritten, since the file is an
intentional historical record.

**Verified end to end, live:** document indexing, VLM image indexing
(a phrase rendered only as pixels inside a PNG was found by Search and
cited by Ask with `source_kind=image`, proving real VLM transcription, not
just that code runs), image-aware Search/Ask, and the organization
workflow (plan → reject → approve → execute → undo). **237 → 249** tests
passing across this work (0 failures) once pointed at a clean database —
see the next section for what "clean" turned out to mean.

Commits: `4160880`, `f13eec9`

---

## Infrastructure/config findings (not code bugs, cost real debugging time)

Recorded here because they look exactly like code regressions and aren't,
and the same traps are easy to fall into again:

- **A pre-existing `omnifile_test` database was not created by this
  codebase.** It carried a multi-tenant schema (`tenant_id NOT NULL` on 7
  tables) plus tables absent from every `.py` file in this repo (`users`,
  `connector_sources`, `google_connections`, …) — the sibling cloud
  implementation's database. Pointing desktop's `METADATA_DATABASE_URL` at
  it produced 21 failed + 24 errors that looked like a broken merge. A
  clean `omnifile_desktop_test` database produced 237 passed / 0 failed on
  the identical code. See `docs/DEVELOPMENT_WORKFLOW.md`'s "Testing
  conventions" section for the sanity-check query.
- **`tests/integration/` is not isolated from pre-existing database rows.**
  It passes clean and fails dirty (100 leftover `jobs` rows from a live
  backend session were enough to fail 4 tests that each passed
  individually) — presenting exactly like a regression. Truncate before a
  suite run if a live backend has shared the database; see the same doc
  section for the command.
- **`.env`'s `METADATA_DATABASE_URL` had the username silently wrong**
  (`USER` instead of `postgres`) after a manual edit only replaced the
  password half of the placeholder — caught by parsing the URL and
  comparing the username, not by reading the file by eye.

---

## Cloud Milestones 1–8

See `omnifile/apps/api_cloud/HANDOFF.md`'s milestone log for the cloud
backend's own history (Google OAuth, tenant isolation, Drive ingestion,
the React UI becoming the primary frontend, the Settings port, the
desktop/cloud/UI consolidation, and the merge-verification milestone) —
kept there rather than duplicated here since that file is cloud-specific
and this one is whole-project.
