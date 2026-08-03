# Changelog

Running record of functional and architectural changes on this branch, kept
in sync with the code. Newest first. Each entry gives the symptom/ask, root
cause where one was found, the fix, and how it was verified — see the linked
commit for the full diff and reasoning.

---

## Retrieval Evaluation: desktop Benchmark page, Corpus Evaluation, Auto Judge

Adds a **Retrieval Evaluation** page to the desktop app hosting two tools, and
fixes several real bugs found while building it. All of it is **test-mode
only**: with the flags unset the page, its route and its code are absent from
the bundle, and the endpoints are not registered.

### Running it

```bash
OMNIFILE_ENABLE_BENCHMARK=1 python -m uvicorn omnifile.apps.api.main:app --port 8000
cd omnifile/apps/ui && pnpm tauri:test    # or pnpm dev:test for the browser
```

`main.py` calls `load_local_env()` at **import** time so the flag can come from
the repo-root `.env` — the router-registration check runs before `lifespan`.
`VITE_ENABLE_BENCHMARK` must live in `omnifile/apps/ui/.env` (Vite only reads
env from the UI directory, so a `VITE_*` var in the repo-root `.env` does
nothing). Query generation and Auto Judge need `GROQ_API_KEY`.

Full detail: **`benchmarks/README.md`** (data layout, code map, invariants) and
**`docs/components/desktop_app.md`** (the page itself).

### Standard Benchmarks (BEIR) — now in the desktop app

- **New `apps/api/routes/benchmark.py`**, a thin wrapper over the existing
  `modules/benchmark/service.py` (no benchmark logic duplicated), plus a shared
  background-job runner: one job at a time (409 otherwise), polled via
  `GET /benchmark/status/{id}`, cancellable via `POST /benchmark/cancel/{id}`.
- **Fixed: every dataset indexed 0 vectors.** A stale schema, not the pipeline.
  `index_dataset` dropped the *permanent* tables but never the *buffer* tables,
  and buffer init uses `CREATE TABLE IF NOT EXISTS`, which cannot add
  newly-introduced columns to an existing table. A per-dataset database created
  by an older build therefore kept a `chunks_buffer` with no
  `image_index`/`source_kind`, so every chunk insert failed
  (`column "image_index" does not exist`), nothing was embedded, and the run
  ended with zero vectors. The reset now drops the buffers too. Verified on the
  real broken `omnifile_beir_nfcorpus`: 0 vectors → 15,658.
- **Fixed: NUL bytes aborted indexing.** Real corpora (BEIR/nfcorpus) contain
  `\x00`, which PostgreSQL `text` rejects; because chunk inserts run through
  `executemany` (psycopg pipeline mode) this aborted the pipeline and produced a
  wall of "pipeline aborted" noise while the document silently failed.
  `ExtractionOrchestrator.extract` now strips NUL at the extraction boundary —
  before chunking, so chunk offsets stay consistent.
- **Fixed: the progress bar never moved.** Both index and score spend most of
  their wall clock *before* any countable unit exists (corpus download, BM25
  build over every chunk), so `total` stayed 0: the bar sat at 0% then jumped to
  100%. The service now emits a `phase_cb` alongside `progress_cb`, the API
  tracks `phase_started_at` so ETA comes from the current phase's own rate, and
  the status exposes `indeterminate`. `batch_run` also never forwarded a score
  progress callback, so batch froze during every scoring phase.
- **Added** JSON/CSV export and a batch mode (index + score every dataset),
  surfaced in the desktop page, the Streamlit view, and `eval_beir.py batch`.

### Corpus Evaluation — retrieval quality on your own documents

Second tool on the same page (`modules/benchmark/application/corpus_eval.py` +
`apps/api/routes/corpus_eval.py`). Guided sequence: **corpus → generate →
review → retrieve → judge → metrics**. Reuses the existing evaluation engine
wholesale — same entities, metrics, JSONL stores, `EvaluationService`, exporter
— and a "project" is just a dataset id, so every store works on it unchanged.

- **Isolated index per project** (`omnifile_eval_<id>`), as BEIR does per
  dataset. The reason matters: search never writes, so this is about *scoping*
  retrieval to the corpus being measured — metrics are meaningless otherwise —
  not about protecting the product index.
- **Queries grounded in a source chunk.** Each generated query is written *from*
  a specific chunk, whose id is stored on the query and pre-seeded as a
  `generated` judgment. That is the only near-certain ground truth available
  without a human, and it turns the job from "label everything" into "confirm or
  correct", giving a real baseline before any manual work.
- **One labelling pass scores every strategy.** Judgments are keyed by
  (query, chunk), independent of which retriever surfaced the chunk; dense,
  sparse and hybrid are all scored from the same set, and the judging queue is
  their deduplicated union (measured: 20 raw results → 8 to judge).
- **nDCG@k** added to `domain/metrics.py` using the graded `Label` gains the
  schema already carried, alongside Precision@k / Hit-Rate@k / MRR.
- **Judging progress** throughout: queries judged, results judged,
  confirmed-by-you vs auto-seeded, and queries with no relevant result found.

### Auto Judge

An LLM labels every unjudged result as a **suggestion**. `JudgmentSource` now
has three values — `human` (authoritative), `generated`, `auto`; the unverified
kinds are marked in the UI and rendered dashed, and any click rewrites the label
as `human`. Human labels are never overwritten.

Cost is the design constraint: one call per (query, result), ~32-token
instruction, passage truncated to 700 chars, `temperature=0` and `max_tokens=5`
on a **separate client** from the answering one. Nothing but the label is
requested. A reply that is not one of the three labels is retried once then left
unjudged; the parser matches "Not Relevant" before "Relevant" so they cannot be
confused.

**Rate limits, not model quality, are the real failure mode.** On Groq's free
tier (30 RPM) six concurrent workers failed 192 of 475 calls to 429s — surfacing
misleadingly as "unusable output". Transient failures now retry with linear
backoff and concurrency is capped at 3; the same run then labelled 392. On the
live project this took coverage 10% → 87%, which lifted Precision@k off its 1/k
ceiling (P@10 0.1000 → ~0.25). Note: with one known-relevant chunk per query,
P@k *cannot* exceed 1/k and is not a measurement — nDCG/MRR/Hit-Rate are the
meaningful numbers until more results are judged.

### Bugs fixed while verifying the above

- **Export buttons did nothing.** The backend was fine (200 + correct headers).
  `<a href download>` is not portable: the attribute is ignored cross-origin and
  the Tauri webview has no download handler. Exports now fetch over the same
  channel every other API call uses and save through a new
  `PlatformAdapter.saveFile` — native Save dialog on desktop
  (`dialog.save` + `fs.writeTextFile`, scoped to the picked file), blob download
  in the browser.
- **Judge buttons did nothing.** `vector_id` is a 63-bit blake2b hash, beyond
  JavaScript's 2^53 safe-integer range, so it was silently rounded in the
  browser and the judgment written against a chunk that does not exist. The tell
  was in the data: every human judgment ended in `00`. Chunk ids now cross the
  wire as **strings**. The judge mutation also had no `onError`, which is why it
  failed silently — added.
- **Local images never rendered.** Three things must agree and two were missing:
  `app.security.assetProtocol.enable` (off by default in Tauri v2), the
  `protocol-asset` cargo feature, and an `img-src` CSP listing **both**
  `https://asset.localhost` *and* `http://asset.localhost` — `convertFileSrc`
  returns the `http` form on Windows/Linux. This also fixes Search's image
  thumbnails, which had never worked on Windows.
- **Image chunks were under-sampled for query generation.** A flat 200-char
  floor kept 78% of text chunks but only 48% of image chunks (VLM captions are
  legitimately shorter), biasing query sets away from images. The floor is now
  per-modality (text 200, image 80): 8/12 → 12/12 on the test corpus. Image
  results also now show the **actual image** while judging — its caption is the
  thing under test, not evidence — and generation uses an image-specific prompt.
- **`File_Discoverer` now accepts a single file**, not only a directory, so an
  explicit selection of documents can be indexed. Deliberate contract change:
  the test asserting `NotADirectoryError` was updated to the new behaviour
  rather than worked around.

### Desktop usability

- **UI zoom** — `Ctrl/Cmd +/-/0` and a stepper in Settings → General, persisted
  with the other durable UI preferences. Implemented by scaling the **root font
  size**: Tailwind sizing is rem-based so type, spacing and controls scale
  together, while viewport units keep resolving against the real window. CSS
  `zoom` was rejected because it also scales `h-svh`, making the shell taller
  than the window and adding an outer scrollbar above 100%.
- **Completion notifications** for indexing and benchmark runs
  (`lib/notifications.ts`). Two deliberately non-redundant channels: an in-app
  toast always fires; an OS notification fires *only* when the window is hidden
  or unfocused. Delivery goes through `PlatformAdapter.notify` (Tauri
  notification plugin / browser Notification API), requests permission lazily on
  first real use, and never throws — a blocked notification must not fail the
  task that triggered it.

### Known issue, pre-existing

`tests/unit/test_retrieval.py::test_dense_on_empty_index_returns_empty` and
`::test_hybrid_finds_rare_token_that_dense_alone_ranks_poorly` fail. Verified
unrelated to this work: they reproduce on a clean database, and none of the
modules they import were modified. Looks like test isolation against the shared
`vectors` table.

---

## Library rename + real empty states for Search and Ask

UI/UX only, no backend changes.

- **"Analyze Organization" → "Organize Library"** on all three occurrences
  (the toolbar button in both desktop and cloud Organization views, and the
  empty-state CTA). Left the in-flight label ("Analyzing…") unchanged --
  the action itself is still read-only clustering, not a reorganization.
- **Search and Ask now show a real "nothing indexed yet" empty state**,
  with an "Add Folder" button that opens the folder picker directly
  (desktop) or points to Library's Drive connection flow (cloud).
  **Found and fixed a real, pre-existing bug while wiring this**: Search's
  existing empty-state check read `apiClient.listSources()`, which is
  permanently fixture-backed (`lib/api/index.ts`'s own comment: "Library
  never calls them at all... there's no real endpoint shaped like this
  interface expects") -- it always resolved to a non-empty fixture
  (`INDEXING_COMPLETED`, a fabricated "D:\Shared\Compliance" source), so
  that empty state could never actually fire regardless of real indexing
  state. Ask had no such check at all before this pass.
- **New `useHasIndexedContent()`** (`features/library/hooks/`) — the one
  real answer to "is there anything to search/ask over," branching on
  `cloudModeEnabled`: desktop reads `useLibrary()`'s `sources` (the same
  persisted store Library itself renders); cloud reads `useCloudIndex()`'s
  status. Shared so Search and Ask can't drift on what "nothing indexed"
  means between the two.
- **New `NoIndexedContentEmptyState`** — one shared empty-state component
  for both pages, so the copy and the CTA can't diverge. Desktop's CTA
  calls `useLibrary().addFolder()` directly (the same action Library's own
  empty state and toolbar button use); cloud's CTA points to Library,
  matching `CloudIndexPanel`'s own established copy for the equivalent
  "not connected" state rather than inventing new cloud wording.
- Search's existing "N sources still indexing" banner is now real too
  (previously driven by the same fixture) and scoped to desktop only --
  cloud has no per-source concept to show a count of.

**Verified:** `SearchPage.test.tsx` updated to seed the real
`useLibraryStore` instead of mocking the dead `listSources` call (the fix
this test now actually exercises); `pnpm test` 20/20 passing,
`tsc`/`lint`/`build` all clean. Live, through the real running UI: cleared
Library's real persisted state and confirmed both Search and Ask show "No
documents indexed yet" / "Add a folder to get started." / "Add Folder";
reseeded a real source and confirmed both pages correctly fall back to
their normal (composer/search bar) view. Confirmed the "Organize Library"
rename renders in both toolbar locations and the empty-state CTA.

---

## Ask page: consistent conversation layout, timestamps, clearer sources

Visual/structural pass only — same `useAsk`/`AskTranscript` streaming
plumbing, same composer, no backend changes.

- **`AskEntry` rewritten** to render the question and the answer as two
  message blocks sharing one layout (avatar + name + timestamp + content)
  instead of a muted question heading above notebook-style prose. Both
  sides now read as one consistent conversation.
- **Avatars**: the assistant uses OmniFile's existing icon mark (already
  added to `assets/branding` for the Home page redesign); the user gets a
  plain neutral circle with a generic person icon — no fabricated identity,
  since there's no real per-user account system yet.
- **Timestamps**: `AskTurn` gained `createdAt` (set once, client-side, at
  submit time in `useAsk` — this is session-only state, nothing persisted
  server-side to source a "real" timestamp from otherwise). Shown as
  "Today, 3:14 PM" or a short date for older turns.
- **Sources**: promoted from small inline pills into a labeled "Sources
  (N)" section with one row per citation — file-type badge (reusing
  Search's `file-type.ts`), filename, page/section — each still opening
  the real file via the same `platform.openFile` call as before.
- **New `AskAboutCard`**: static, non-interactive context for new users
  ("Ask questions about your indexed documents..."), shown in a slim right
  rail (`lg:` breakpoint and up, matching `HomePage`'s existing responsive
  convention) alongside the transcript. Purely informational text, not a
  feature surface, so it can't imply functionality that isn't there.
- **Deliberately not added**: like/dislike, an overflow menu, or a
  "Suggested Questions" panel — none has a backend to act on. A control
  that does nothing is worse than no control, the same reasoning already
  applied to the Search Inspector's cloud-actions gap.

**Verified:** `pnpm test` 20/20 passing, `tsc`/`lint`/`build` all clean
(same 4 pre-existing warnings, no new ones). Live, through the real
running UI against a freshly indexed folder: asked "What is a digital
twin?", got a real streamed answer citing `twin_notes.txt`; confirmed via
DOM inspection — exactly one avatar image, zero like/dislike elements,
zero overflow-menu buttons, no "Suggested Questions" text anywhere on the
page, and the source row rendering its file-type badge. The About card
was confirmed present (and correctly hidden below the `lg` breakpoint,
matching intent) by resizing the viewport live.

---

## Cloud: Organization (AI clustering) view, closing the last parity gap

**Context:** the third and final missing-functionality item from the
desktop/cloud feature-parity pass — Library's Organization view (read-only
AI clustering, the newest desktop feature at the time of that pass) had no
cloud counterpart.

**Why this one could wait for the previous entry's fix first:** desktop's
`POST /organize` requires a real, currently-existing folder path on disk.
Before this pass, cloud's Drive downloads landed in an untracked
`tempfile.mkdtemp()` that nothing cleaned up in a predictable way — usable
by accident, not something to build a feature on. The previous entry's fix
(`TenantServices.last_drive_temp_dir`, cleaned up in a bounded, deliberate
way) made the tenant's downloaded folder a reliable thing to point the
organization agent at.

**Fix:** `apps/api_cloud/routes/organize.py` (new) — same `plan()`-only
contract as desktop (nothing calls `execute()`/`undo()`; no files ever
move), pointed at `TenantServices.last_drive_temp_dir` instead of a
request-supplied path, since cloud has exactly one Drive folder per tenant
and nothing for a client to choose. 400s if nothing has been indexed yet, or
if an index is still running (analyzing a half-downloaded folder would
produce a nonsense/incomplete cluster proposal).

`OrganizeFileOut`/`OrganizeFolderOut`/`OrganizeResponse` moved into
`apps/api_shared/wire.py` (same pattern as the previous entry's Settings
models and Milestone 6's search/ask contracts), with an
`OrganizeResponse.from_scheme()` helper both apps' routes call instead of
each hand-building the same nested list comprehension; desktop's
`apps/api/routes/organize.py` refactored to use it, no behavior change.

**Frontend:** `LibraryPage`'s cloud body gained the same List/Organization
tab structure desktop already has (previously cloud rendered only
`CloudIndexPanel`, with no tabs at all). The empty/analyzing/populated
states were extracted out of desktop's inline JSX into a shared
`OrganizationView` component so both modes render identically off
`OrganizationTree` — not two implementations of the same three states.
New `analyzeCloudOrganization()` (`real-organize.ts`, no path argument,
`credentials: getFetchCredentials()`) and `useCloudOrganize()` hook mirror
desktop's `analyzeOrganization()`/inline state, minus the per-source
`Promise.all` desktop needs and cloud doesn't (one tenant, one folder,
one call). "Analyze Organization" is disabled until an index has actually
completed (`discoveryDone && !active`, the same gate `CloudIndexPanel`
already uses for its own "Completed" badge).

**Verified:** `tests/unit/test_drive_routes.py::test_organize_400_when_nothing_indexed_yet`
(passed — the reachable-without-a-real-Drive-account case); `tsc -b --noEmit`
and `eslint .` clean, same 4 pre-existing warnings, no new ones. Desktop
import isolation reconfirmed. **Not live-verified**: analyzing a real,
successfully-indexed Drive folder needs a real signed-in browser session and
real Drive content, unavailable in this environment — see the manual test
plan handed back with this pass.

Commit: (pending)

---

## Search UI: result hierarchy, file-type colors, image thumbnails

Visual/structural pass over Search's results list and Inspector panel —
same two-column `SearchWorkspace` layout, same search bar, same
search/metadata/Open/Reveal/Copy Path functionality. No backend changes.

- **New `features/search/lib/file-type.ts`** — one place mapping a file
  extension to a label, a `lucide-react` icon, and a fixed identity color
  (red=PDF, blue=Word, orange=PowerPoint, green=CSV, purple=image,
  slate=plain text — the same convention Explorer/Office file icons use).
  Both `ResultRow` and `InspectorPanel` had their own inline
  `extensionOf`/`fileNameOf` duplicated before this; consolidated.
- **Result rows**: colored file-type badge replaces the flat mono-color
  tag; per-file match count added (`group.chunks.length`, already
  computed, just not shown before); highlight styling bumped from
  `font-semibold` to `font-bold` at higher background opacity for
  "highlight the searched term more clearly."
- **Image thumbnails**: `PlatformAdapter` gained `getAssetUrl(reference)` —
  the desktop adapter uses Tauri's `convertFileSrc` (already permitted by
  `tauri.conf.json`'s CSP `img-src ... asset: https://asset.localhost`,
  unused until now) to turn a local path into a loadable `<img src>`; the
  web adapter returns `null` (no filesystem to read from a browser tab).
  An image result shows the real thumbnail when available, the purple
  file-type icon otherwise — never a broken image or a placeholder box.
- **Inspector panel**: reordered fields to the requested hierarchy (Path →
  Modified → Indexed → Page → Section → Type → Matched text), added the
  same file-type badge as the results list, and split the pane into an
  independently-scrolling content area plus a `shrink-0` action bar so a
  long matched-text passage can never push Open/Reveal/Copy Path off
  screen.
- **Desktop and cloud both verified** to use the identical three actions
  (Open, Reveal in Folder, Copy Path) — confirmed neither
  `apps/api_cloud`'s search response nor any platform adapter has a Drive
  link to wire up "Open in Google Drive"/"Copy Link" with, so those were
  **not** added (would be new, unimplemented functionality, not a UI
  change). Documented as a known gap in `docs/UI_ARCHITECTURE.md` rather
  than silently dropped or faked.

**Verified:** `pnpm test` — 20/20 passing (all pre-existing
highlight/group-results/selection/SearchPage tests still green against the
new components). `tsc`/`lint`/`build` all clean. Live, through the real
running UI against a freshly indexed folder: a `.txt` result showed the
slate TXT badge, 4 highlighted occurrences of the query term, and "1
match"; a `.png` result — indexed and VLM-captioned for real — showed the
purple image badge (thumbnail correctly absent in this browser-tab test
environment, which has no Tauri asset access, confirming the fallback path
rather than a broken image); the Inspector showed all six metadata fields
in the requested order plus the three real actions. Cloud backend
reconfirmed importable and unaffected (`apps/api_cloud.main` loads clean);
Search/Inspector have zero mode-specific code, so this applies identically
to both without a separate cloud pass.

Commit: `452dfd4`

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

## Cloud: indexing cancel + per-tenant Settings AI section (feature parity)

**Context:** continuing the desktop/cloud feature-parity pass below, two of
the three gaps it identified as missing (not buggy) functionality.

**1. No way to cancel an in-progress cloud indexing run.** Newly relevant:
the previous entry means Drive indexing can now actually hit slow,
rate-limited VLM calls the same way desktop's image indexing does, which is
exactly what desktop needed a cancel action for.

**Fix:** `POST /index/cancel` (`apps/api_cloud/routes/index.py`) stops the
tenant's active run via `engine.stop()` — a real drain (every worker thread
joined, so an in-flight VLM call finishes first), a safe no-op if nothing is
running, same semantics desktop's `DELETE /index` already relies on. Cloud
has no per-path "remove folder" concept (one tenant, one Drive folder), so
cancelling is the whole capability needed, not cancel-then-delete.
`CloudIndexPanel` shows a "Cancel indexing" button while a run is active.

**2. Cloud had no `/settings` route** (AI provider/model/temperature),
already flagged as open work in `apps/api_cloud/HANDOFF.md`'s "Next
milestone" section.

**Fix:** `apps/api_cloud/routes/settings.py` (new) — same
`GET/POST /settings` + `POST /settings/test-connection` shape as desktop,
but scoped per-tenant instead of one process-wide config.
`TenantServices` gained `generation_config`/`retrieval_config`/`provider`
fields (same defaults desktop's `app.state` starts with — `GenerationConfig()`
→ Groq), mutated in place on `POST /settings` so it actually rebuilds that
tenant's `AnswerService` (matches desktop's own `_rebuild_answer_service`
reasoning — a value nobody reads isn't a real settings toggle).

`SettingsIn`/`SettingsOut`/`TestConnectionResult` moved into
`apps/api_shared/wire.py` (byte-identical shape between the two apps — same
pattern Milestone 6 used for search/ask) with desktop's route refactored to
import them instead of duplicating; no behavior change there.

**One real, separate bug found while wiring the frontend:** `real-settings.ts`
never sent `credentials`, unlike `real-search.ts`/`real-ask.ts`. Harmless
against desktop's cookie-less `apps/api`, but would have silently failed
CORS against cloud's credentialed `apps/api_cloud` the same way the earlier
"Desktop Search/Ask: fixed Failed to fetch" bug did — fixed by calling
`getFetchCredentials()` like the other two clients already do.
`SettingsPage`'s AI/Advanced sections now render in both modes, gated on
"signed in" (cloud) / "always" (desktop) instead of "desktop only"; the
`["settings"]` query key gained `cloudModeEnabled` so switching modes can't
show one mode's cached config while the other is active.

**Verified:** `pytest tests/unit/test_cloud_settings_routes.py` — 4 passed
(auth required, fresh-tenant defaults, `defaultTopK` update persists,
provider-switch resets to that provider's defaults). A 5th cross-tenant
isolation test was removed after it reliably hit this environment's already-
documented Python 3.14 native access-violation on a second real
embedding-model load in one pytest process (see HANDOFF.md's "Known
issues") — not a defect in this feature; tenant isolation is already
structurally proven by `test_cloud_tenant_isolation.py` for the same
`TenantServiceRegistry` every field here rides on. `tsc -b --noEmit` and
`eslint .` both clean, same 4 pre-existing warnings, no new ones. Desktop
import isolation reconfirmed (`import omnifile.apps.api.main` still loads
zero `api_cloud` modules). Not live-verified against a real Groq/Ollama
round-trip or a real signed-in browser session in this environment — see
manual test plan.

Commit: `c63fdb2`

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
