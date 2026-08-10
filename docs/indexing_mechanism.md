# How OmniFile Indexes Files

How a folder of documents and images becomes one searchable index. Covers the mechanism only —
for retrieval (how a query finds results), see [`retrieval.md`](retrieval.md). For image analysis
in depth, see [`image_indexing.md`](image_indexing.md); this document is the shorter, unified
version covering text and images together.

---

## The core mechanism

Every file — regardless of type — becomes a **job**: one row in a `jobs` table, tracked through a
status that *is* its position in the pipeline. A file's text is chunked directly; every image in
it — standalone, or embedded inside a document — is sent to a **vision-language model (VLM)** that
returns a caption and a text transcription. Both kinds of text are chunked, embedded, and stored in
the **same** index, so one search reaches paragraphs and pictures alike. There is no separate image
database and no second vector space.

```
Discovery → Extraction → Image analysis → Embedding → Storage
             (text)         (images)
```

Each stage is a pool of **concurrent worker threads** that atomically claim jobs by status, do one
unit of work, and hand off through **transient buffer tables** — never a single-threaded loop.

---

## Every file is a job

* `jobs` (Postgres): one row per file — `job_id`, `file_path`, `status`, retry counters.
* `job_id` is an **opaque surrogate key** (`uuid4().hex`), minted once when a file is first seen and
  never recomputed. It used to be a hash of content + size + mtime — that meant every real edit
  minted a *new* job_id, and the previous version's metadata/chunks/vectors were never cleaned up
  (permanent duplicate entries on every edit, and a rename was invisible since the old row's path
  just sat there stale forever). See [`docs/indexing/pipeline/1.discovery.md`](indexing/pipeline/1.discovery.md)
  for the current identity/change-detection mechanism and [`docs/CHANGELOG.md`](CHANGELOG.md) for
  the fix.
* A worker **claims** a job with `SELECT ... FOR UPDATE SKIP LOCKED`: it atomically moves one row
  from `status = queued_X` to `status = X`-ing, so two threads never process the same job.

Status machine (text-only file): `queued_extract → extracting → queued_embed → embedding →
queued_store → storing → done`. A file with images inserts `analyzing_images` between extraction
and embedding (see barrier, below). Any failure moves a job to `failed`, with an `error_code` a
recovery policy can act on.

---

## Text: extraction & chunking

`ExtractionWorker` (`stage_workers.py`) reads a file via its format's `Extractor`
(`PDFExtractor`, `DOCXExtractor`, `PPTExtractor`, `TextExtractor`), then chunks **per page/slide**,
not one joined string — so a chunk never straddles a page boundary and can be attributed to the
page it came from. `RecursiveChunker` also detects markdown headings and attributes each chunk to
the nearest one as `section_title`. Chunk rows go to `chunks_buffer`; basic metadata (page count,
title, a 500-char summary) is recorded alongside.

A file with **no text and no images** fails (`ERR_EXTRACT_EMPTY`); a scanned PDF with images but no
text layer is fine — its images carry the content.

---

## Images: two sources, one VLM

An image reaches analysis from one of two places:

| | Standalone image | Embedded image |
|---|---|---|
| What | An image **file** | A picture **inside** a PDF/PPTX |
| Discovered by | The folder walk, like any file | Extraction, pulled out of its document |
| Its chunks belong to | Its own job | The **parent document's** job |
| Queue | `jobs` (`queued_analyze_image`) | `extracted_images` (one row per image) |

`Extractor.extract_images()` is per-format: PDF pulls every embedded raster via PyMuPDF (dedup by
xref); PPTX walks each slide's image **relationships**, not `PICTURE`-typed shapes — most images in
a real deck are picture *fills* on shapes, not `PICTURE` shapes. DOCX/TXT have no image extraction
yet. Each extracted image is written to a scratch file and enqueued in `extracted_images`.

`ImageWorker` (`image_analysis/application/image_worker.py`) sends the image to the VLM
(`IVisionClient` → `OpenAICompatibleVisionClient`), which returns one JSON result:

* **caption** — a description of the image.
* **text** — a verbatim transcription of any readable text (screenshots, tables, diagrams, equations).
* **indexable** — the model's own judgement; `false` for decorative images (logos, icons, dividers),
  which are recorded as seen but contribute no chunks.

`caption` + `text` are joined (`ImageAnalysis.searchable_text()`) and chunked by the **same**
chunker, embedded by the **same** embedder, stored in the **same** tables as document text — an
image is only as searchable as the words the VLM can read out of it; there is no image-similarity
search.

---

## The atomicity barrier

A document's text is ready instantly; its images take slow model calls. Storing the two separately
risks a **half-indexed** file if the process dies in between. Rule: a file stores completely, or
not at all.

A document with images is parked at `JobStatus.ANALYZING_IMAGES` after extraction until **every**
image it emitted is *resolved* — succeeded **or** permanently failed (one bad image must not sink
the whole document). `JobsBuffer.release_parent_if_ready()` is one atomic, race-safe `UPDATE`:
flips the parent to `queued_embed` iff no `extracted_images` row for it is still non-terminal.
Called by whichever `ImageWorker` resolves the last image, and again as a backstop by housekeeping.
A standalone image needs no barrier — it's its own unit.

---

## Concurrency: worker pools & buffers

Per-stage worker counts are independently configurable (`WorkerConfig`); each is a real pool of OS
threads, not a round-robin. Class defaults: `extract_workers=1`, `image_analysis_workers=2`,
`embed_workers=1`, `store_workers=1` — Storage stays at 1 by design, since its writes must stay
ordered (metadata before chunks before vectors). The demo UI raises extraction/embedding workers for
throughput on a real run; the engine places no upper bound.

Workers hand off through **transient buffer tables** — `chunks_buffer`, `vector_buffer`,
`metadata_buffer`, `extracted_images` — deleted once a job reaches `done` and passes its retention
window (`HousekeepingWorker`). A worker never talks to another worker directly; it only reads/writes
buffers and the job's status.

---

## Schema: the composite chunk key

A chunk is identified within its job by **`(job_id, image_index, chunk_index)`**:

* `image_index = -1` — the document's own text.
* `image_index >= 0` — text from the *m*-th image.

This lets a document's prose and its images' text coexist under one job without colliding.
`source_kind` (`"text"` / `"image"`) rides alongside on every chunk, search result, and citation.
`chunk_vector_id()` — a deterministic hash of `job_id : image_index : chunk_index` — is shared by
the chunk row and its vector, so re-indexing a file overwrites its own vectors rather than
orphaning them.

---

## Permanent storage

`StorageWorker` persists in a fixed order — **metadata → chunks → vectors** — since `chunks` FKs to
`metadata`, and vectors are only meaningful once their chunk text is resolvable:

| Table | Grain | Holds |
|---|---|---|
| `metadata` | 1 / file | name, path, size, title, summary |
| `chunks` | 1 / chunk | text + `image_index`/`source_kind` + page/section, keyed by `vector_id` |
| `vectors` | 1 / chunk | the pgvector embedding, same `vector_id` |

All three live in one PostgreSQL database (pgvector extension) — not a separate vector store.

---

## Resilience

* **Per-call retry** — a failed VLM call retries inline (default 3×, linear backoff) before the
  image is recorded as failed.
* **Round-robin API keys** — `GROQ_API_KEYS` (comma-separated) spreads VLM calls across several
  keys; every attempt, including a retry, draws the next key, so a rate-limited key's retry lands
  on a different one automatically.
* **Job-level retry** — a failed job (any stage) is re-queued by `HousekeepingWorker` per
  `error_policies.py`, with backoff and a max-retry cap. A permanently-failed *embedded* image is
  the one exception: it does **not** get re-queued once its parent may have already proceeded —
  re-running it later would break the atomic-store guarantee.
* **Resume after a restart** — stopping the app (or a crash) mid-index and starting again resumes
  exactly where it left off, no scheduler required: `TextIndexingEngine.start()` reclaims any job or
  image orphaned mid-stage by a dead process, and releases any document whose images had already all
  resolved before the process died.

---

## Files

| File | Role |
|---|---|
| `modules/discoverer/` | Walks folders, computes `job_id`, routes images vs documents |
| `modules/extractor/` | Per-format text + `extract_images()` (PDF, PPTX) |
| `modules/chunker/` | `RecursiveChunker` — per-page chunking, heading-aware `section_title` |
| `modules/image_analysis/` | `IVisionClient`, `OpenAICompatibleVisionClient`, `KeyRotator`, `ImageWorker` |
| `modules/embedding/` | `LocalEmbeddingService` — same embedder for text and image-derived chunks |
| `modules/buffer/` | `JobsBuffer`, `ExtractedImagesQueue`, the transient buffer tables |
| `modules/metadata_storage/` | `PostgresMetadataDB`, `PostgresChunkStore` — permanent tables |
| `modules/storage/` | `PgVectorStore` — the permanent `vectors` table |
| `modules/text_indexing/application/` | `TextIndexingEngine`, stage workers, `WorkerOrchestrator`, `HousekeepingWorker` |
| `config/worker.py`, `config/image_analysis.py` | Worker counts, timeouts, VLM endpoint/keys |
