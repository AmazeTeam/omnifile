# Image Indexing (as built)

How OmniFile understands images today: one vision-language model call per image, whose output is
indexed as ordinary text — no separate image database, no separate query path.

This document describes **what is in the tree**. For a from-zero walkthrough of the whole flow
(discovery → extraction → the VLM → the barrier → search), see the onboarding write-up:
**[How OmniFile Understands Images](https://claude.ai/code/artifact/8f93b9f8-b0bb-4879-a61c-da4724bfb22e)**.

---

## The one decision everything else follows from

An earlier plan ran six specialised models per image (caption, OCR, object detection, scene
recognition, table extraction, plus a classifier to route between them). That was replaced with a
**single VLM call** that returns three fields as JSON:

* `caption` — a semantic description of the image.
* `text` — a verbatim transcription of any readable text (screenshots, tables, labelled diagrams,
  equations all fold in here).
* `indexable` — the model's own judgement of whether the image carries meaningful content, so
  decorative images (logos, icons, dividers) are recorded as seen but contribute nothing to search.

`caption` + `text` are joined into one blob (`ImageAnalysis.searchable_text()`), chunked by the
**same chunker**, embedded by the **same text embedder**, and stored in the **same** `chunks` /
`vectors` tables as document text. Structured table extraction and CLIP-style image-similarity
search were both considered and dropped: nothing in the product's use cases needs them, and both
would have required a second, parallel storage/query path for no proven benefit.

Consequence: an image is only as searchable as the words a VLM can read out of it. There is no way
to search "images that look like X" — only "images that are *about* X" or contain X as text.

---

## Two sources, one destination

| | Standalone image | Embedded image |
|---|---|---|
| What | An image **file** (`.png`, `.jpg`, …) | A picture **inside** a PDF / PPTX |
| Discovered by | The folder walk, like any file | The Extraction stage, pulled out of its document |
| Its chunks belong to | Its own job | The **parent document's** job |
| Queue | `jobs` (status `queued_analyze_image`) | `extracted_images` (one row per image) |
| A hit cites | The image file | "document X, page 5, image 2" |

Making an embedded image's text belong to its **parent's** job (not its own) is deliberate: it
matches how a person thinks about where information lives, and lets one search result carry both a
document's prose and its figures.

---

## Extraction: pulling images out of documents

`Extractor.extract_images()` (default: none) is overridden per format:

* **PDF** (`PDFExtractor`) — every embedded raster image via PyMuPDF, deduplicated by xref (the
  same image referenced from multiple pages is emitted once).
* **PPTX** (`PPTExtractor`) — every slide's image **relationships**, not `PICTURE`-shaped shapes.
  Matching shape type found 1 image in a 95-slide real deck; walking image relationships found 46 —
  most images in a real deck are picture *fills* on shapes, not `PICTURE` shapes. If images go
  missing from a format, suspect the extractor before the model.
* **DOCX / TXT / MD / CSV** — no image extraction yet (`extract_images()` returns `[]`).

Each extracted image is written to a scratch file (`data/images/<job_id>/<image_index>.<ext>`,
configurable) and enqueued as an `extracted_images` row under the parent job. Housekeeping deletes
a job's scratch directory once it reaches `done`.

---

## The fan-in barrier

A document's text is ready the instant it's extracted; its images take slow model calls. Storing
the two separately would leave a document **half-indexed** if the process died in between — this
system's persistence rule is that a file stores completely or not at all.

So a document with images does not proceed to embedding immediately. After extraction it is parked
at `JobStatus.ANALYZING_IMAGES` until every image it emitted has *resolved* (succeeded **or**
permanently failed — a single unreadable image must not sink an otherwise-good document):

```
queued_extract → extracting
    │  text  → chunks_buffer (image_index = -1)
    │  images → extracted_images rows, one per image
    ▼
analyzing_images  ◄── barrier: parked here until every image is resolved
    ▲   │
    │   │  ImageWorker (N concurrent): claim → VLM → write chunks under the PARENT job
    │   │  (image_index = the image's own index) → decrement/check
    └───┘
    ▼  the image that resolves the SET releases the parent
queued_embed → embedding → queued_store → storing → done   (text + image chunks together)
```

`JobsBuffer.release_parent_if_ready()` is one atomic, race-safe `UPDATE`: flips the parent to
`queued_embed` **iff** no `extracted_images` row for it is still non-terminal. Called by whichever
`ImageWorker` finishes an image last, and again as a backstop by `HousekeepingWorker.sweep()`.

A standalone image needs no barrier — it is its own unit; it goes straight from analysis to
`queued_embed` (with zero chunks if judged non-indexable, same as a decorative embedded image).

---

## Schema: the composite chunk key

A chunk is identified within its job by **`(job_id, image_index, chunk_index)`**:

* `image_index = -1` — the document's own text.
* `image_index >= 0` — text derived from the *m*-th image.

This is what lets a document's prose chunks and its image chunks coexist under one job without
colliding. `source_kind` (`"text"` / `"image"`) rides alongside for display. Both columns are on
`chunks_buffer`, `vector_buffer`, and the permanent `chunks` table; `SearchResult` and `Citation`
carry them too, so a UI can badge a hit "🖼 image #2, page 5" and render the picture next to it.

`chunk_vector_id(job_id, image_index, chunk_index)` — a deterministic blake2b hash — is the same
id used for both the chunk row and its vector, so re-indexing a file overwrites its own vectors
rather than orphaning them, exactly as it did before images existed.

---

## Retry, rate limits, and multiple API keys

* **Per-call retry**: `ImageAnalysisConfig.max_retries` (default 3) retries a single VLM call
  inline with linear backoff before the image is recorded as failed. One failure shape is
  deliberately **not** retried: Groq's `json_validate_failed` (its JSON-mode validator rejecting
  the model's output) with an *empty* `failed_generation` means the model wrote no content at
  all — consistent with a hosted safety/content-moderation stop, not a token-budget problem, so
  more `max_tokens` cannot fix it (unlike the *non-empty* case, which genuinely is a truncated
  reply and does get the token-doubling retry). `openai_vlm.py::_classify` tells the two apart
  from the parsed error body; a refusal fails immediately with a readable `VLMRefusedError`
  instead of retrying a foregone conclusion three times. See `docs/CHANGELOG.md`, "VLM refusal on
  sensitive images surfaced as a raw JSON error blob."
* **Job-level retry**: a permanently-failed *standalone* image job re-queues through the normal
  `error_policies` / `HousekeepingWorker` path, like any other failed job. A failed *embedded*
  image row does **not** get a housekeeping requeue — re-running it after its parent already
  proceeded would break the atomic-store guarantee; it stays terminally failed and its parent
  proceeds without it.
* **Round-robin across API keys**: `GROQ_API_KEYS` (comma-separated, `.env`) lets a large indexing
  or benchmark run spread VLM calls across several keys instead of hitting one key's rate limit.
  `KeyRotator` (thread-safe, `modules/shared/key_rotation.py`) rotates on **every** attempt,
  including retries, so a rate-limited key's retry lands on a different key automatically. This is
  the same single key source and rotation the LLM/Ask stage uses (`config/groq_keys.py`) — one key
  configured still works fine, it just degenerates to always using it.

---

## Resume after a restart

Stopping the app (or a crash) mid-index and starting again picks up exactly where it left off, no
scheduler process required — `TextIndexingEngine.start()` reclaims stuck state immediately:

* `reclaim_stuck_jobs()` — any job left mid-stage by a dead process (main-branch mechanism, applies
  to standalone image jobs too).
* `reclaim_stuck_images()` — any `extracted_images` row orphaned in `analyzing_image`.
* `release_ready_parents()` — any document parked at the barrier whose images had already all
  resolved before the process died (closes the window between the last image finishing and the
  release call firing).

---

## Provider

`ImageAnalysisConfig` (`omnifile/config/image_analysis.py`) targets an OpenAI-compatible vision
endpoint — Groq (`qwen/qwen3.6-27b`, verified working) for the current POC, or a locally-hosted
open VLM in production (`ImageAnalysisConfig.for_ollama()`), matching the product's "runs on your
own hardware" positioning. Swapping providers is a config change (`base_url` + `model` + key), not
new code — the same pattern `GenerationConfig` already uses for the text LLM.

---

## Known limitations

* **DOCX images are not extracted.** Only PDF and PPTX pull embedded images out today.
* **No image-similarity search.** Deliberately out of scope (see above) — only text-about-the-image
  is searchable.
* **A superseded document's old images are not cleaned up**, same pre-existing limitation as text
  chunks (see `docs/retrieval.md`'s "Known limitations").
* **`ImageWorker` uses the whole chunker on caption+text**, usually producing one chunk per image;
  a very text-dense screenshot could still split into more than one.

---

## Files

| File | Role |
|---|---|
| `config/image_analysis.py` | `ImageAnalysisConfig` — endpoint, model, retries, API keys, scratch dir |
| `modules/image_analysis/contracts/vision_client.py` | `IVisionClient` port |
| `modules/image_analysis/infrastructure/openai_vlm.py` | `OpenAICompatibleVisionClient` — the adapter |
| `modules/image_analysis/infrastructure/key_rotation.py` | `KeyRotator` — thread-safe round-robin |
| `modules/image_analysis/infrastructure/image_encoding.py` | Downscale + base64-encode an image for the VLM |
| `modules/image_analysis/application/image_worker.py` | `ImageWorker` — standalone + embedded paths, barrier release |
| `modules/extractor/infrastructure/extractor.py` | `PDFExtractor` / `PPTExtractor` `.extract_images()` |
| `modules/buffer/infrastructure/buffer.py` | `ExtractedImagesQueue`; `JobsBuffer.release_parent_if_ready()` |
| `modules/text_indexing/application/stage_workers.py` | `ExtractionWorker._enqueue_images`; `chunk_vector_id` |
| `modules/text_indexing/application/housekeeping.py` | `reclaim_stuck_images`, `release_ready_parents` |
| `modules/shared/schemas.py` | `JobStatus.ANALYZING_IMAGES`, `ImageAnalysis`; `image_index`/`source_kind` on `ChunkData`/`ChunkRecord`/`SearchResult`/`Citation` |
| `e2e/views/images.py` | Streamlit gallery: every indexed image + its VLM text |
| `tests/integration/test_image_pipeline.py` | Real end-to-end proof (standalone + embedded, fake VLM) |
