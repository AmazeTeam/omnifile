# Vector & Embedding Weaknesses

Desktop. Status: audited, one gap fixed, tested, verified end to end against
real PostgreSQL. In PR #17 (open, mergeable).

## 1. The real problem

Retrieval answers from whatever is in the vector store. If a replaced or
deleted document leaves embeddings behind, OmniFile keeps citing content that
no longer exists — with a citation pointing at a file that now says something
else. That is a correctness and integrity problem, not a theoretical one: the
user cannot tell a stale answer from a current one.

## 2. What was found

Most of this was **already correct**, from the recently merged stable-file-identity
work. Verified rather than assumed, by running the replacement scenario against
the real pipeline and real database:

```
index "OLD-7319"            -> dense 1, sparse 1, hybrid 1
modify file to "NEW-4827", re-index
"NEW-4827"                  -> dense 1, sparse 1, hybrid 1
"OLD-7319"                  -> dense 0, sparse 0, hybrid 0
```

The identity model the task asks for exists:

| Concept | Where it lives |
|---|---|
| Source identity | `metadata.path_normalized` (unique index) |
| Version identity | `metadata.content_hash`, plus per-page hashes |
| Job identity | `job_id`, an opaque surrogate **reused** across edits |
| Provenance | `chunks.job_id`, `page_number`, `image_index`, `source_kind`, `metadata.created_at/updated_at` |

Discovery re-indexes a changed file under its *existing* `job_id`
(`_reindex_existing`), and extraction cleared changed pages, whole jobs for
page-less formats, and pages that vanished when a document shrank. So no new
identity or provenance model was needed, and none was built.

**The one real gap: old data was deleted before its replacement existed.**

`ExtractionWorker` deleted a changed page's **permanent** chunks and vectors
the moment it re-read that page. The new chunks go only to the transient
`chunks_buffer` there; they do not reach permanent storage until
`StorageWorker` runs — after embedding, and after the image fan-in barrier
(`ANALYZING_IMAGES`). Anything failing in that window — an embedding error, a
storage error, a VLM barrier that never releases, a killed process — left the
document with **neither** version. It had been searchable; now it was not, and
nothing reported that.

This is exactly the ordering the brief warns against: *do not delete the old
valid version before the new version is fully committed.*

## 3. What was fixed

Deletion moved from extraction to the commit, in
`StorageWorker._replace_previous_version`
([stage_workers.py](../../omnifile/modules/text_indexing/application/stage_workers.py)).
It runs inside `_persist_chunks`, after the new rows have been read out of the
buffer and immediately before they are written — so nothing is destroyed until
its replacement is in hand.

Scoping is what keeps the page-skip optimization intact:

- **Pages present in the new chunk set** are the pages being rewritten. Their
  old chunks and vectors are replaced.
- **Unchanged pages are absent from that set** (they were never re-extracted),
  so their stored chunks survive untouched. Deleting them would have destroyed
  data that nothing was going to rewrite.
- **Page-less formats** (TXT/DOCX/MD/CSV) carry `page_number = None` and are
  rewritten wholesale, so the whole job is replaced.
- **Image-derived chunks ride along** — they share the parent `job_id` and carry
  the page they came from, so replacing a page also removes the VLM caption/OCR
  text extracted from that page's images.

**Stale-page clearing stays in extraction, deliberately.** A page that vanished
from the document cannot be recomputed at commit time (a page absent from the
new chunk set is indistinguishable from an unchanged one there), and clearing
it early loses nothing: that content no longer exists in the source, so no
later failure could have preserved anything worth keeping.

Nothing else was changed. Source deletion (`DELETE /index`) already removes
metadata, chunks, vectors and job rows for every job under a path, and with a
stable `job_id` there is exactly one job per source — so there are no
"historical versions" left to sweep. The cancel/drain logic was not touched.

## 4. Key files

| File | Change |
|---|---|
| `modules/text_indexing/application/stage_workers.py` | `StorageWorker._replace_previous_version` + `_delete_permanent` (new); `_persist_chunks` calls it before `save_many`; `ExtractionWorker.run_once` no longer clears changed pages or whole jobs |
| `tests/unit/test_version_replacement.py` | new — 8 tests |

`_clear_page` / `_clear_whole_job` remain in `ExtractionWorker`; only the
stale-page caller is left.

## 5. Tests and verification

[`tests/unit/test_version_replacement.py`](../../tests/unit/test_version_replacement.py)
— 8 tests using fake stores, so the failure window can be injected precisely:

- Replacing one page removes exactly that page and **leaves the unchanged page
  intact** — the assertion that would fail if the fix broke page-skip.
- Page-less formats replace the whole job.
- Image-derived chunks are replaced along with their page.
- A first-time index deletes nothing.
- **A job whose extraction produced no chunks replaces nothing** — it must not
  wipe the last good version on its way to failing.
- Ordering is pinned in source: rows read → empty-guard → replace → save, and
  extraction no longer contains `_clear_whole_job` and calls `_clear_page`
  exactly once (the stale-page path).

**End-to-end against real PostgreSQL and the real engine**, before and after
the change — index `OLD-7319`, modify to `NEW-4827`, re-index, then query all
three strategies:

```
NEW-4827 -> dense 1, sparse 1, hybrid 1
OLD-7319 -> dense 0, sparse 0, hybrid 0
```

Dense, BM25/sparse and hybrid all drop the old version, so the sparse index is
refreshed correctly too. Probe data was removed from the database afterwards.

**Regression:** 360 unit tests pass. The 2 `test_retrieval` failures are
pre-existing and documented in `CLAUDE.md`.

## 6. Remaining trade-offs

- **The commit is not a single transaction.** `_persist_chunks` deletes then
  writes through the same store, and vectors are written by a later call. A
  crash *between* those leaves the same hole this change closes, just in a much
  narrower window (milliseconds, no network or model call in between, versus
  the previous window spanning embedding and the whole VLM barrier). Closing it
  fully means one transaction across the chunk and vector stores, which is a
  larger change to the storage layer than this brief allows.
- **A failed re-index leaves the old version searchable but the file changed on
  disk.** That is the intended trade — stale-but-present beats absent — but it
  does mean a citation can lag the file until indexing succeeds. The job is
  marked `failed` and visible in Library.
- **Stale pages are still cleared before commit.** Justified above, but it is a
  real asymmetry: a document that shrinks and then fails to re-index loses the
  removed pages immediately.
- **Provenance is adequate, not rich.** A retrieved chunk resolves to source
  path, `job_id`, page/image index, `source_kind`, and metadata timestamps —
  enough to trace any hit. There is no version history: the previous version is
  gone, not archived, so "what did this say last week" is unanswerable by
  design.
- **Not verified for cloud.** The fix is in shared `modules/`, so cloud
  inherits it, but the end-to-end run was desktop-only.
