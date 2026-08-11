# File Tracking and Re-Indexing Mechanism

Scope, narrowed: **only** how OmniFile knows what it has already indexed and
decides whether/what to re-index. The rest of the pipeline (extraction,
chunking, embedding, storage) is mentioned only where it's the direct
mechanism a tracking or invalidation decision depends on.

All of this lives in the desktop indexing path
(`modules/discoverer`, `modules/text_indexing/application/discovery_producer.py`,
`modules/metadata_storage`), not the cloud backend (`apps/api_cloud`), which
ingests from Google Drive on a structurally different path.

---

## 1. How OmniFile knows what it has already indexed

The single source of truth is the permanent `metadata` table (created by
`modules/shared/postgres_init.py:METADATA_TABLE` +
`METADATA_IDENTITY_COLUMNS`), one row per indexed file, keyed by `job_id`.
Every "have I seen this file" question is answered by looking this table up
— never by re-deriving an identity from the file itself.

`MetadataDB` (`modules/metadata_storage/contracts/metadata_db.py`,
implemented by `PostgresMetadataDB` in `infrastructure/postgres.py`) exposes
exactly two lookups used for this:

- **`get_by_path(path_normalized)`** — "is a file already known at this
  location?" Used on every discovery scan, for every file, before anything
  else.
- **`get_by_job_id(job_id)`** — "what do I already have on record for this
  identity?" Used when re-indexing an already-known file, and when checking
  whether a *different* path used to hold a file that's now missing (rename
  detection).

If you find code elsewhere that tries to look up or recompute a file's
identity some other way (e.g. hashing content to find a match), that code
predates the current design and is wrong for the reasons in §3.

---

## 2. Where tracking state actually lives (and why restarts don't lose it)

Three columns on `metadata`, written by `modules/discoverer/domain/hashing.py`
+ `DiscoveryProducer`, all in the permanent PostgreSQL database:

| Column | What it is |
|---|---|
| `job_id` (`TEXT PRIMARY KEY`) | Opaque identity — see §3 |
| `path_normalized` (unique index, `idx_metadata_path_normalized`) | Lookup key for "do I know this path" |
| `content_hash` | Full-file hash — the basis for "did the bytes change" |

Plus, for paginated documents (PDF today), one row per page in the `pages`
table (`job_id, page_number` → `content_hash`) — see §5.

**Nothing about file tracking is held in process memory.** There is no
in-memory index, cache, or set of "known files" that a restart would lose —
every discovery scan re-derives its decisions by querying `metadata`/`pages`
fresh. This is what makes restarting the backend (or the whole app) a
non-event for tracking correctness: the next scan behaves identically to one
run by a process that had been up the whole time, because it's reading the
exact same durable rows either way. (Job *processing* state — whether an
already-tracked file's re-index is mid-flight — is a separate concern with
its own recovery path; see §8.)

---

## 3. File identity and hashing: what's used, and why

Two concerns, deliberately kept separate (`hashing.py` module docstring):

### 3.1 Identity — `job_id`
An opaque `uuid4().hex`, minted once (`uuid4().hex` in
`DiscoveryProducer._enqueue_new` / `_reconcile_new_and_renamed`,
`discovery_producer.py:342,401`) and **never recomputed**. It carries no
information about the file's path or content — it's a bare surrogate key.

This was not always true: `job_id` used to be derived from
`content + size + mtime`. That meant every real edit minted a *new*
`job_id`, silently orphaning the previous version's indexed data forever
(no code path ever connected the old and new identities), and a rename was
completely invisible — the stale row's path just sat there. The opaque-key
redesign is what `docs/CHANGELOG.md`'s "File identity is now stable..."
entry documents.

### 3.2 Path lookup — `path_normalized`
Computed by `hashing.normalize_path()`: lower-cased, trailing dots/spaces
stripped (Windows silently drops these from real filenames — `report.pdf`
and `report.pdf.` are the same file on disk). This is a *matching* key only,
never displayed — the real, case-preserving `path` column is untouched by
it.

### 3.3 Change detection — `content_hash`
Computed by `hashing.compute_file_hash()`: blake2b (16-byte digest) over the
**entire file**, streamed in 1 MiB blocks (bounded memory regardless of file
size). Deliberately whole-file, not a prefix or `size+mtime` proxy — an
earlier version hashed only the first 8KB, which could miss a real edit
landing after that prefix (e.g. an in-place overwrite that preserves
timestamps), silently leaving stale content indexed.

**This hash is used only to decide "did the bytes change" — never as
identity.** Two files with identical content at two different paths get two
different `job_id`s and are never merged
(`tests/integration/test_stable_identity.py::
test_identical_content_at_different_paths_is_not_merged`).

### 3.4 Per-page hash — `pages.content_hash`
For paginated formats only (currently PDF — extraction reports a page
number). One row per `(job_id, page_number)`, written by
`StorageWorker._persist_page_hashes` (`modules/text_indexing/application/
stage_workers.py:728`) from the page's **chunked and rejoined** text, not
the raw extracted text. This exact representation must match on both write
and read: `ExtractionWorker.run_once` (§5) hashes the same way when deciding
whether to skip a page on the next re-index — hashing a different
representation would simply never match, even when nothing changed.

---

## 4. Detection: new / unchanged / modified / moved / deleted

All of this happens in one place: `DiscoveryProducer.seed()`
(`modules/text_indexing/application/discovery_producer.py:133`), called
once per folder scan (Add folder, or Sync/re-scan). For each file the
filesystem walk yields, in order of increasing cost:

### 4.1 Unchanged — zero additional cost
`MetadataDB.get_by_path(path_normalized)` finds a row, and both
`size_bytes` and `last_modified` (compared with a 1-second tolerance via
`_mtime_changed`, line 443 — needed because a fresh `os.stat` value and a
value round-tripped through PostgreSQL's `TIMESTAMPTZ` are rarely bit-for-
bit equal even when nothing changed) match the stored record exactly
(line 246). **No hash is computed.** Nothing is enqueued.

### 4.2 Touched, not really changed
Path is known, but the stat moved. A full `content_hash` is computed and
compared against the stored value (line 251-264). If it **matches**, the
file wasn't really edited (a `touch`, or a tool that preserves-then-
restores timestamps) — `MetadataDB.update_stat()` records the new
size/mtime so the *next* scan can fast-skip via §4.1 again, but **nothing
re-indexes**.

### 4.3 Really changed → re-index triggered
Path is known, stat moved, **and** the freshly computed `content_hash`
differs from the stored one (line 266-267). This is the only condition
under which a known file triggers re-indexing. `_reindex_existing()`
(line 360) fires:
- `MetadataDB.upsert_identity()` writes the new hash/path under the
  **same** `job_id`.
- `JobsBuffer.update_status()` resets the job to `queued_extract` (or
  `queued_analyze_image` for a standalone image file), with `retry_count`
  reset to 0 — this is what actually schedules the re-index; a stage worker
  claims it from there.
- The metadata row — and every citation ever issued against this `job_id`
  — survives the reset untouched.

Discovery itself does **not** clear any previously indexed chunks/vectors/
images at this point; that happens downstream, scoped as tightly as
possible (§6), because discovery has no per-page information to do it
precisely.

### 4.4 New, or a rename
No row at the file's current normalized path (line 219). Two subcases:

- **A rename is structurally impossible** — nothing is indexed anywhere
  under the scanned root yet (`could_have_renames`, computed once per
  `seed()` call via `MetadataDB.list_job_ids_by_path_prefix`, line 177).
  The file is enqueued as brand-new immediately: fresh `job_id`, fresh
  `content_hash` recorded (`_enqueue_new`, line 401).
- **A rename is possible** — something else is indexed under this root. The
  file is held (not yet enqueued) until the whole scan finishes. Once it
  has, `_reconcile_new_and_renamed()` (line 282) matches every held file's
  `content_hash` against every previously-known path that **didn't** show
  up in this scan (`missing_by_hash`, line 320):
  - **Hash matches a missing path** → treated as a rename, not a new file.
    `_apply_rename()` (line 347) calls `MetadataDB.update_path()`, which
    updates `path` **and** the derived `path_normalized`/`name`/`extension`
    columns to match (see §7.2 for why all three must move together).
    **No re-index is triggered** — `job_id`, chunks, and vectors are
    untouched, since none of them are keyed by path.
  - **No match** → genuinely new file, fresh `job_id` minted.
  - Ambiguity, accepted as-is: if multiple missing files share a content
    hash (e.g. copies of a template, one of which moved), first match wins
    (`missing_by_hash.setdefault`, line 331) — not resolved further.

### 4.5 Deleted — not a detected case at all
There is no fifth bucket. A deleted file simply never appears in a scan, so
it never reaches any of the branches above. **Nothing in the codebase
compares "what's on disk now" against "what's on record" to notice a file
is gone** — see §9.1.

---

## 5. Exactly when re-indexing is triggered

Two distinct trigger points, at two different granularities:

1. **File-level, at discovery** (§4.3): a scan's `content_hash` differs from
   the stored one. This is the *only* thing that puts a file back into the
   pipeline. Discovery runs on Add-folder and on an explicit Sync/re-scan —
   it is a one-shot manual scan, not a live filesystem watcher
   (`WorkerConfig.discovery_debounce_seconds` defaults to `0.0`/off, since
   there's no continuously-running watcher for it to protect against
   mid-write reads of).
2. **Page-level, during re-extraction** (`ExtractionWorker.run_once`,
   `stage_workers.py:154`, see §6): once a file-level re-index has already
   been triggered by (1), each page is independently re-hashed and compared
   against its own stored hash (`pages.content_hash`) to decide whether
   *that page* actually needs new chunks/embeddings, or can be left alone.

There is no separate "check if re-index needed" call independent of a scan
— re-indexing is entirely a byproduct of running `DiscoveryProducer.seed()`
over a folder.

---

## 6. How unnecessary re-indexing is avoided

Three layered checks, cheapest first:

1. **Size + mtime match → skip entirely, no hash.** (§4.1) The overwhelming
   majority of files on a repeat scan hit this and cost one indexed lookup,
   nothing else.
2. **Content hash matches despite a stat change → skip re-index, just
   refresh the stat.** (§4.2) Catches false positives from (1) without ever
   re-running extraction/chunking/embedding.
3. **Within a real re-index, per-page hash comparison → skip unchanged
   pages.** Only engaged when `ExtractionWorker` has all four of
   `chunk_store`, `vector_store`, `vector_buffer`, `metadata_db` wired
   (`page_skip_enabled`, `stage_workers.py:175`) — otherwise every re-index
   falls back to full-document reprocessing. For each page with a real page
   number: chunk it (cheap, local text splitting — happens regardless),
   hash the chunked text, compare against `MetadataDB.get_page_hashes(job_id)`
   (line 248-255). A match discards this run's chunks for that page and
   leaves its existing chunks/vectors/images completely untouched — not
   re-embedded, not re-sent to the VLM.

**Known, accepted limitation on (3)**: matching is by page **number**, not a
stable page identity. Inserting or deleting a page shifts every later
page's number, so all of them look "changed" even when their content
didn't move — safe, just not optimal. This optimizes the same-page-count
edit, which is the common case.

**Formats with no page concept at all** (DOCX/TXT/CSV/MD — extraction always
reports `page_number = None`) get none of (3): a real re-index always fully
reprocesses the whole file. There's exactly one "page" for these formats,
so there's nothing finer to skip.

---

## 7. How a change is handled: what gets replaced/invalidated, and how

### 7.1 Content changed (§4.3)
Re-indexed under the same `job_id` (identity never changes). What's
invalidated depends on granularity:

- **A changed page** (paginated formats): `ExtractionWorker._clear_page()`
  (`stage_workers.py:447`) deletes that page's rows from the permanent
  `chunks` table, removes its vectors from `PgVectorStore` by id, and
  deletes its `extracted_images` rows — scoped to exactly that
  `(job_id, page_number)`, nothing else touched.
- **A page that disappeared** (document got shorter): same `_clear_page`,
  plus `MetadataDB.delete_page_hashes()` drops its now-meaningless stored
  hash (line 288-292) — otherwise a stale hash for a page number that no
  longer exists would linger forever (harmless, since nothing would ever
  compare against it again, but not cleaned up either).
- **Non-paginated formats**: `_clear_whole_job()` (`stage_workers.py:431`)
  — same three deletes, scoped to the whole `job_id` — runs once, the first
  time the single "page" is reprocessed on a re-index.
- **Standalone image files**: `ImageWorker._clear_stale_standalone_chunks`
  (`modules/image_analysis/application/image_worker.py`) — a whole-job
  clear is exactly as precise as page-scoping here, since a standalone
  image always writes at the fixed `image_index = 0`.

**Numbering after a clear is never reused.** New chunk/image indices always
continue upward from the job's current maximum
(`ChunkStore.get_max_chunk_index`, `IImageJobQueue.get_max_image_index`) —
never derived from the page number, never restarted at 0. This is what
makes clearing-then-reprocessing safe without any kind of migration: a
cleared page's freed slot numbers can never collide with an untouched
page's still-live rows, because numbers only ever move forward.

### 7.2 Moved / renamed, content unchanged (§4.4)
Same `job_id`. `MetadataDB.update_path()` refreshes **three** columns
together: `path`, and — as of the fix in `docs/CHANGELOG.md`, "refresh
name/extension/path_normalized on rename" — the derived `path_normalized`,
`name`, and `extension` too. Before that fix, only `path` was updated,
which had two consequences: the UI showed the pre-rename filename forever,
and — the more serious one — every scan *after* the rename would keep
missing the cheap §4.1/4.2 fast path at the file's new location (since
`path_normalized` still pointed at the old one) and fall through to the
expensive rename-reconciliation path again, indefinitely, even though the
file had stopped moving.

No chunks or vectors are touched by a rename — they're keyed by `job_id`,
never by path, so there's nothing to invalidate.

### 7.3 Vectors specifically: upsert, not append
`StorageWorker._persist_vectors` (`stage_workers.py:702`) removes any
pre-existing vector rows for the ids about to be written, then adds the new
ones — an idempotent overwrite pattern, not a blind append. Without the
remove-first step, a re-index whose ids happen to repeat (which they do,
by design — ids are deterministic from `(job_id, image_index, chunk_index)`)
would fail outright rather than silently duplicate.

---

## 8. Persistence across app restarts

Covered in full in §2: **identity and change-detection state is not
in-memory at all** — it's the `metadata`/`pages` tables, queried fresh on
every scan. A restart changes nothing about how the next scan's tracking
decisions are made.

The one restart-sensitive piece is **job processing state** — whether an
already-triggered re-index is mid-flight — which is a separate, smaller
concern from tracking itself:

- If the app is closed (or crashes) while a job is `extracting`/`embedding`/
  `storing`, that job's row simply sits in that `-ing` state in the `jobs`
  table (also PostgreSQL — durable).
- On the next `TextIndexingEngine.start()`, `reclaim_stuck_jobs()`
  (`modules/text_indexing/application/housekeeping.py:114`) resets every
  such job back to its `queued_*` state, unconditionally — reasoning: a
  fresh `start()` already refuses to run if an engine is already live, so
  any job still `-ing` at this point can only be left over from a previous,
  now-dead process, never something legitimately in flight to wait out.
  This is what makes "close the app mid-index, reopen later" resume the
  interrupted file's processing rather than silently losing track of it or
  needing a fresh full re-scan.
- This reclaim only ever affects jobs **already** flagged for
  (re-)processing — it does not itself decide whether a file needs
  re-indexing at all. That decision is still made fresh by §4 on the next
  actual scan.

---

## 9. Edge cases and limitations

1. **Deleted files are never detected.** (§4.5) No code path compares "what
   used to be on record under this root" against "what this scan actually
   saw" for anything other than resolving a rename candidate — and even
   that comparison only fires when *something else* in the same scan is
   unmatched. A file deleted with nothing new/moved to prompt reconciliation
   leaves its `metadata`/`pages`/`chunks`/`vectors` rows exactly as they
   were, indefinitely — it keeps appearing in search results and citations
   for a file that no longer exists on disk. The only removal path in the
   whole codebase is explicit and whole-folder: `DELETE /index`
   (`apps/api/routes/indexing.py:106`), used when a user removes an entire
   indexed folder from the UI. There is no per-file equivalent.
2. **Renamed and edited in the same scan is not detected as a rename.**
   Rename-matching is purely by `content_hash` (§4.4) — if the content also
   changed, the new path's hash won't match the old path's stored hash, so
   the match fails. The new path is treated as an entirely new file (fresh
   `job_id`, full re-index from scratch); the old row is never touched or
   marked stale. Net effect: two entries for what's really one file,
   indefinitely, since nothing later reconciles them either.
3. **Per-page skip is page-number-based, not page-identity-based.** (§6)
   Inserting/deleting a page shifts every later page's number, making them
   look changed even when their content didn't move.
4. **First-match-wins on a shared content hash during rename detection.**
   (§4.4) An explicit, accepted ambiguity for files that happen to share
   exact byte content.
5. **A schema change to `metadata`/`pages` needs a real `ALTER`, not just a
   `CREATE TABLE IF NOT EXISTS`.** The latter is a no-op against a table
   that already exists in an older shape — `METADATA_IDENTITY_COLUMNS` in
   `modules/shared/postgres_init.py` is the example of doing this correctly
   (explicit `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`).
6. **Debounce is off by default** (`WorkerConfig.discovery_debounce_seconds
   = 0.0`) — a file modified within the last few seconds is *not* held back
   from a scan by default, since this pipeline is a one-shot manual scan
   rather than a live watcher reacting to every save event. If a live
   watcher is ever added, it would need this turned on to avoid hashing a
   half-written file.
