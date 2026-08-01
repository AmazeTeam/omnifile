# Retrieval Design Document

> ## ⚠️ Historical document — read [`retrieval.md`](retrieval.md) for what was actually built
>
> This is the **pre-implementation design doc**, written against commit `e3d5e2d`. It is kept for
> its rationale (why hybrid, why RRF, why BM25, why chunk text must be stored) — that reasoning
> still holds and is worth reading.
>
> Its **descriptive** sections ("what exists today") and its **storage-layer plan** are now out of
> date. The retrieval layer was integrated onto a chunk-storage design that had been built
> independently, so the following differ from what this document proposes:
>
> | This document says | As built |
> |---|---|
> | Extend the existing `MetadataDB` port with 3 chunk methods | Separate **`ChunkStore`** port + `PostgresChunkStore` adapter |
> | `upsert_chunks` / `get_chunks_by_vector_ids` / `iter_all_chunks` | `save_many` / `get_by_vector_ids` / `get_all` |
> | Column `chunk_text` | Column **`text`** |
> | DDL in `metadata_storage/infrastructure/schema.py` | `shared/postgres_init.py` |
> | Entities in `retrieval/domain/entities.py` | `shared/schemas.py` (all dataclasses live in `shared/`) |
>
> The `chunks` table itself — keyed by `vector_id`, FK to `metadata` with `ON DELETE CASCADE` — was
> arrived at independently in both designs and is unchanged.

**Status:** Superseded design draft (see banner above)
**Scope:** Design only — no implementation. No source files were modified in producing this document.
**Audience:** OmniFile engineering team
**Basis:** Static analysis of the repository at branch `the-claude-plan` (commit `e3d5e2d`).

> **Reading note.** Every factual claim about the current system is anchored to a file path and,
> where useful, a line number. Where something does **not** exist, this document says so explicitly
> rather than assuming it does. Sections 1–3 are descriptive (what *is*); sections 4–10 are
> prescriptive (what *should be*).

---

## 1. Project Overview

### 1.1 Architectural style

OmniFile follows a **modular / hexagonal (ports-and-adapters)** architecture. The convention is
applied consistently across every module under `omnifile/modules/`:

| Layer | Directory | Role |
|---|---|---|
| **Contracts** | `<module>/contracts/` | Abstract ports (ABCs). No third-party implementation detail. |
| **Domain** | `<module>/domain/` | Pure data structures and business rules. |
| **Application** | `<module>/application/` | Orchestration and use cases. |
| **Infrastructure** | `<module>/infrastructure/` | Concrete adapters (FAISS, PostgreSQL, SQLite, SentenceTransformers). |

The discipline is real, not aspirational. For example
[`storage/contracts/vector_store.py:2`](../omnifile/modules/storage/contracts/vector_store.py:2)
carries an explicit review note keeping FAISS out of the port:

> *"keep the port implementation-agnostic (no faiss import; FAISS lives only in FaissStore)"*

Runtime processes are separated from business logic. `omnifile/apps/` holds **thin entry points**
only; the wiring lives in a single composition root,
[`text_indexing/application/factory.py`](../omnifile/modules/text_indexing/application/factory.py).

```mermaid
graph TB
    subgraph Apps["omnifile/apps/ — thin runtimes"]
        W["worker/main.py"]
        S["scheduler/main.py"]
        A["api/main.py<br/>(EMPTY STUB)"]
    end

    subgraph Engine["text_indexing — orchestration"]
        F["factory.py<br/>composition root"]
        E["engine.py"]
        O["worker_orchestrator.py"]
        SW["stage_workers.py"]
        HK["housekeeping.py"]
    end

    subgraph Stages["Stage components"]
        D["discoverer"]
        X["extractor"]
        C["chunker"]
        EM["embedding"]
    end

    subgraph Persist["Persistence"]
        B["buffer — SQLite<br/>(transient)"]
        VS["storage — FAISS<br/>(permanent)"]
        MD["metadata_storage — PostgreSQL<br/>(permanent)"]
    end

    R["retrieval<br/>(EMPTY STUBS)"]

    W --> F
    S --> HK
    A -.->|not wired| R
    F --> E --> O --> SW
    SW --> D & X & C & EM
    SW --> B
    SW --> VS & MD
    R -.->|planned| VS
    R -.->|planned| MD

    style A fill:#ffe0e0,stroke:#c00
    style R fill:#ffe0e0,stroke:#c00
```

### 1.2 Data flow: document → index

The pipeline is a **status-driven job queue**. Jobs advance through a state machine defined in
[`shared/schemas.py:9-17`](../omnifile/modules/shared/schemas.py:9) (`JobStatus`). Each stage worker
atomically claims a job *by status*, does one unit of work, and advances the status.

```mermaid
stateDiagram-v2
    [*] --> queued_extract: DiscoveryProducer
    queued_extract --> extracting: ExtractionWorker claims
    extracting --> queued_embed: text extracted + chunked
    queued_embed --> embedding: EmbeddingWorker claims
    embedding --> queued_store: vectors produced
    queued_store --> storing: StorageWorker claims
    storing --> done: FAISS + PostgreSQL written
    extracting --> failed
    embedding --> failed
    storing --> failed
    failed --> queued_extract: Housekeeping retry
    failed --> queued_embed: Housekeeping retry
    failed --> queued_store: Housekeeping retry
    done --> [*]: Housekeeping prunes buffers
```

Claiming is race-free. `JobsBuffer.claim_next`
([`buffer/infrastructure/buffer.py:85-96`](../omnifile/modules/buffer/infrastructure/buffer.py:85))
opens a `BEGIN IMMEDIATE` transaction, selects one row and flips its status inside that transaction,
so two worker threads cannot claim the same job. SQLite runs in WAL mode with a 30-second busy
timeout ([`buffer.py:24`, `:50`](../omnifile/modules/buffer/infrastructure/buffer.py:24)) to support
genuine multi-threaded writes.

**Stage by stage:**

1. **Discovery** — `DiscoveryProducer` walks the target path, deduplicates against the permanent
   metadata store, and inserts a `jobs` row plus a `metadata_buffer` row per file.
2. **Extraction** — `ExtractionWorker.run_once`
   ([`stage_workers.py:116-183`](../omnifile/modules/text_indexing/application/stage_workers.py:116))
   calls `ExtractionOrchestrator.extract(path)`, joins page contents into one string, chunks it via
   `IChunker`, and writes each chunk to the **ChunksBuffer**. It also records `title`, `page_count`
   and a `summary` (first 500 chars) into the metadata buffer.
3. **Embedding** — `EmbeddingWorker.run_once`
   ([`stage_workers.py:223-271`](../omnifile/modules/text_indexing/application/stage_workers.py:223))
   reads the chunks back, embeds them in batches of `embed_batch_size` (default 32), and writes
   vectors to the **VectorBuffer** as JSON.
4. **Storage** — `StorageWorker.run_once`
   ([`stage_workers.py:314-384`](../omnifile/modules/text_indexing/application/stage_workers.py:314))
   upserts metadata into PostgreSQL and adds vectors to FAISS under deterministic int64 IDs, then
   calls `vector_store.save()`.
5. **Housekeeping** — `HousekeepingWorker.sweep`
   ([`housekeeping.py:119-127`](../omnifile/modules/text_indexing/application/housekeeping.py:119))
   deletes buffered artifacts for `done` jobs past the retention window, recovers stuck jobs, and
   re-queues retryable failures with backoff.

### 1.3 Data flow: query → results

**This flow does not exist.** There is no implemented retrieval path in the repository. The
`retrieval` module contains five files, each a single comment line and nothing more:

| File | Full contents |
|---|---|
| `retrieval/application/search_services.py` | `# vector_search.py, hybrid_search.py` |
| `retrieval/application/reranker.py` | `# reranker.py` |
| `retrieval/application/citation_builder.py` | `# citation_builder.py` |
| `retrieval/contracts/search_interface.py` | `# search_engine_interface.py` |
| `retrieval/domain/entities.py` | `# query.py, search_result.py` |

`apps/api/routes/search.py` is likewise a single comment (`# routes/search.py`), and
`apps/api/main.py` is `# main.py - FastAPI entry point`. **There is no running API.**

The only *demonstration* of end-to-end search lives in test and script code —
[`tests/integration/test_text_pipeline.py:202`](../tests/integration/test_text_pipeline.py:202) and
[`scripts/real_e2e.py:189`](../scripts/real_e2e.py:189). Both reconstruct the FAISS-ID → chunk
mapping by re-hashing forward from chunk rows that are *still in the buffer*. Section 2.4 explains
why that technique is unavailable to a production retrieval service.

---

## 2. Current Project Status

### 2.1 Fully implemented

| Component | Location | Notes |
|---|---|---|
| Job queue + artifact buffers | `buffer/infrastructure/buffer.py` | SQLite, WAL, atomic `claim_next`, FK cascade. |
| Buffer DDL | `shared/buffers_init.py` | 4 tables with indexes. |
| Chunker | `chunker/infrastructure/chunker.py` | `RecursiveChunker` over LangChain's splitter. |
| Embedding (text) | `embedding/infrastructure/local_embedding.py` | SentenceTransformers. |
| Embedding (multimodal) | `embedding/infrastructure/{clip,multimodal}_embedding.py` | CLIP adapters present. |
| Vector store | `storage/infrastructure/vectore_store_repo.py` | 482 lines; thread-safe, atomic save, dimension validation. |
| Metadata store | `metadata_storage/infrastructure/postgres.py` | psycopg3, upsert semantics. |
| Extraction | `extractor/` | Orchestrator + adapters. |
| Discovery | `discoverer/` | Walk + hashing. |
| Stage workers | `text_indexing/application/stage_workers.py` | All three stages. |
| Orchestrator / engine / factory | `text_indexing/application/` | Real threads, injectable adapters. |
| Housekeeping | `text_indexing/application/housekeeping.py` | Cleanup, stuck recovery, retry policy. |
| Config | `config/{worker,scheduler,timeouts,env}.py` | Centralised; secrets via env. |
| Tests | `tests/unit/` (9 files), `tests/integration/` (1) | Includes `test_vector_storage.py`. |

### 2.2 Partially implemented

- **Chunk offsets.** `RecursiveChunker._find_offset`
  ([`chunker.py:35-43`](../omnifile/modules/chunker/infrastructure/chunker.py:35)) uses
  `full_text.index(chunk)`, which returns the **first** occurrence — wrong for any repeated text —
  and returns `-1` on failure. Its own docstring calls it "Approximate". This matters for citations
  (Section 9).
- **Chunk provenance columns.** `chunks_buffer` declares `page_number`, `section_title`,
  `paragraph_index` ([`buffers_init.py`](../omnifile/modules/shared/buffers_init.py)), but
  `ExtractionWorker` never populates them
  ([`stage_workers.py:147-156`](../omnifile/modules/text_indexing/application/stage_workers.py:147)) —
  they are always `NULL`.
- **Multimodal path.** Embedding adapters exist; `apps/worker/image_workers.py` is an empty stub, so
  there is no image indexing pipeline.
- **`config/api.py`** — a stub whose own comment reads *"stub pending real settings"*.

### 2.3 Not implemented

> **Stale as of today — this list describes commit `e3d5e2d`, not the current
> tree.** Nearly everything below has since been built: the retrieval module,
> the API layer, BM25/sparse retrieval, a cross-encoder reranker, the agentic
> module (`modules/agentic/`, the organization agent), and image indexing
> (`apps/worker/image_workers.py` is no longer a stub). Kept verbatim as a
> historical record of the starting point — see the banner at the top of this
> file, and [`retrieval.md`](retrieval.md) for what actually exists.

- **The entire retrieval module** (5 empty stubs, listed in Section 1.3).
- **The entire API layer** — `main.py`, `dependencies.py`, `routes/indexing.py`, `routes/search.py`,
  `websocket/status.py` are all empty stubs.
- **Any BM25 / lexical / sparse index.** No BM25 code, no inverted index, no PostgreSQL full-text
  search (`tsvector`) column, no dependency. Confirmed absent from
  [`pyproject.toml`](../pyproject.toml).
- **Any re-ranker.** No cross-encoder, no `CrossEncoder` import.
- **A durable chunk-text store.** See 2.4 — this is the critical gap.
- **A FAISS-ID → chunk mapping.** See 2.4.
- **Agentic layer** (`modules/agentic/`), **monitoring** (`modules/monitoring/`), and
  **indexing_management** (`modules/indexing_management/`) — all stubs.

### 2.4 Two blocking gaps found during analysis

These are the most important findings in this document. Neither is a retrieval-module concern; both
must be resolved *outside* retrieval before retrieval can function at all.

#### Gap A — chunk text is deleted, permanently

Chunk text is written **only** to `chunks_buffer`
([`stage_workers.py:147-156`](../omnifile/modules/text_indexing/application/stage_workers.py:147)).
The permanent metadata table
([`metadata_storage/infrastructure/schema.py`](../omnifile/modules/metadata_storage/infrastructure/schema.py))
has **no chunk table and no text column** — it is one row per `job_id` with file attributes plus a
500-character `summary`.

Housekeeping then deletes the buffered chunks once a job is `done` and past retention:

```python
# housekeeping.py:143-146
self._metadata_buffer.delete_by_job_id(job_id)
self._chunks_buffer.delete_by_job_id(job_id)   # <-- chunk text destroyed
self._vector_buffer.delete_by_job_id(job_id)
self._jobs.delete_by_job_id(job_id)
```

**Consequence:** after a successful index plus one housekeeping sweep, the only surviving artefacts
are (a) 384-dimensional float vectors in FAISS and (b) one metadata row per file. The text those
vectors were computed from is gone. A search service therefore **cannot return a snippet**, cannot
build a citation, cannot feed a re-ranker, and cannot build a BM25 corpus.

#### Gap B — FAISS IDs are one-way hashes

Vector IDs are generated by `chunk_vector_id`
([`stage_workers.py:61-72`](../omnifile/modules/text_indexing/application/stage_workers.py:61)):

```python
digest = hashlib.blake2b(f"{job_id}:{chunk_index}".encode("utf-8"), digest_size=8).digest()
return int.from_bytes(digest, "big") & _ID_MASK
```

This is a **cryptographic digest** — deterministic forward, not invertible. FAISS `search()` returns
these int64 IDs ([`vectore_store_repo.py:379`](../omnifile/modules/storage/infrastructure/vectore_store_repo.py:379)),
and **nothing in the repository maps an ID back to its `(job_id, chunk_index)`**. Grep across the
codebase finds only four call sites, all of which hash *forward* from chunks they already hold.

The port's own docstring
([`vector_store.py:14-18`](../omnifile/modules/storage/contracts/vector_store.py:14)) flags this as
open work: *"This mapping is finalized at integration so search hits can be joined back to
chunks/metadata."* **That integration has not happened.**

> **Summary:** FAISS search currently returns opaque integers that resolve to nothing. Gaps A and B
> together mean retrieval is not merely unimplemented — it is *not yet possible*. Fixing them is
> step 0 of the roadmap.

### 2.5 Which modules belong to the Retrieval layer

**Owned by Retrieval** (this team implements and maintains):

- `omnifile/modules/retrieval/contracts/` — search ports
- `omnifile/modules/retrieval/domain/` — `Query`, `SearchResult`, `RetrievalCandidate`
- `omnifile/modules/retrieval/application/` — dense, sparse, fusion, re-rank, search service
- `omnifile/modules/retrieval/infrastructure/` — **does not yet exist**; to be created for the BM25
  adapter

**Consumed by Retrieval, owned elsewhere** (read-only dependencies):

- `modules/storage/` — `IVectorStore` / `FaissStore`
- `modules/embedding/` — `EmbeddingService` (query embedding)
- `modules/metadata_storage/` — `MetadataDB` (filters, citation fields)
- the future chunk store (Gap A)

**Consumers of Retrieval:** `apps/api/routes/search.py`, `modules/agentic/`.

---

## 3. Existing Components

### 3.1 Chunking — `modules/chunker/`

**Purpose:** split extracted document text into embeddable units.
**Contract:** `IChunker.chunk(text: str, job_id: str) -> list[ChunkData]`.
**Implementation:** `RecursiveChunker` wrapping `RecursiveCharacterTextSplitter`, defaults
`chunk_size=512`, `chunk_overlap=128`, separators `["\n\n", "\n", " ", ""]`.
**Output:** `ChunkData(job_id, chunk_index, text, start_offset, end_offset)`
([`shared/schemas.py:31-37`](../omnifile/modules/shared/schemas.py:31)).

**Retrieval relevance:** `chunk_size=512` is measured in **characters, not tokens** (`length_function=len`).
Against `all-MiniLM-L6-v2`'s 256-token window that is comfortably safe — roughly 128 tokens per
chunk — so no truncation occurs, but chunks are smaller than the model could use. The 25% overlap is
reasonable for recall.

### 3.2 Embedding — `modules/embedding/`

**Purpose:** convert text (and images) to vectors.
**Contract:** `EmbeddingService.embed(chunks: list[dict], job_id: str) -> list[EmbeddingResult]`,
where each dict carries `chunk_id` and `text`.
**Implementation:** `LocalEmbeddingService` — a `SentenceTransformer` loaded by name; default
`sentence-transformers/all-MiniLM-L6-v2` ([`config/worker.py`](../omnifile/config/worker.py)),
producing **384-dimensional** vectors.
**Output:** `EmbeddingResult(vector: list[float], job_id: str, chunk_id: str)`.

**Retrieval relevance — a contract mismatch.** The interface is **document-oriented**: it requires a
`job_id` and a list of chunk dicts. A search service needs to embed *one free-text query* that
belongs to no job. Retrieval can work around this by passing a synthetic job id, but that is a code
smell. Section 7.2 proposes adding an `embed_query` method.

Note also that `all-MiniLM-L6-v2` is a **symmetric** model — it does not use asymmetric
query/passage prefixes — so query and document embeddings are directly comparable without special
handling. This is convenient now but constrains future model swaps (Section 9).

### 3.3 Vector store — `modules/storage/`

This is the **most mature component in the repository** and needs no changes for retrieval.

**Contract:** `IVectorStore` — `add`, `search`, `remove`, `save`, `load`.
**Implementation:** `FaissStore`, 482 lines. Notable properties:

- **Cosine similarity** via `IndexFlatIP` over L2-normalised vectors
  ([`vectore_store_repo.py:114-115`, `:138`](../omnifile/modules/storage/infrastructure/vectore_store_repo.py:114)).
  Scores are in `[-1, 1]` and directly comparable — useful for score-based fusion.
- **`IndexIDMap2`** wrapper, so caller-supplied int64 IDs are preserved.
- **Thread-safe** — every public method takes an `RLock`.
- **Atomic persistence** — temp file + `os.replace`, with cleanup on failure
  ([`:218-262`](../omnifile/modules/storage/infrastructure/vectore_store_repo.py:218)).
- **Dimension and model validation on load**, preventing a mismatched index from silently returning
  garbage ([`:182-215`](../omnifile/modules/storage/infrastructure/vectore_store_repo.py:182)).
- **Sentinel filtering** — `-1` IDs removed from results; `top_k` clamped to `ntotal`.
- **`health_check()` / `stats()`** — ready for an API health endpoint.

**Two behaviours retrieval must handle:**

1. `search()` **raises `EmptyIndexError`** on an empty index
   ([`:352-353`](../omnifile/modules/storage/infrastructure/vectore_store_repo.py:352)) rather than
   returning an empty list. The dense retriever must catch this and degrade to zero results, not
   propagate a 500.
2. `IndexFlatIP` is an **exhaustive brute-force** index — O(N·d) per query, exact but linear.
   Section 9 covers when this stops being acceptable.

### 3.4 Metadata storage — `modules/metadata_storage/`

**Purpose:** permanent, queryable record of every indexed file.
**Contract:** `MetadataDB` — `upsert_basic`, `upsert_inferred`, `exists`, `get_by_job_id`,
`delete_by_job_id`.
**Implementation:** `PostgresMetadataDB` (psycopg3, `dict_row`), self-creating schema.
**Schema:** a single `metadata` table keyed by `job_id` with `path`, `name`, `extension`,
`size_bytes`, `created_at_file`, `last_modified`, `title`, `author`, `page_count`, `language`,
`summary`, `created_at`, `updated_at`.

**Retrieval relevance:** this table supplies **citation fields** (path, name, title, page_count) and
is the natural home for **metadata filters** (by extension, date range, language). It has **no chunk
table** — Gap A.

Also note the API surface is **`get_by_job_id` only** — there is no batch fetch. Resolving 50 search
hits spanning 30 documents would issue 30 sequential queries, each opening its own connection
(`_connect()` per call, no pooling). Section 7.2 addresses this.

### 3.5 Existing entities

| Entity | Location | Fields |
|---|---|---|
| `JobStatus` | `shared/schemas.py:9` | 8-state enum |
| `BasicMetadata` | `shared/schemas.py:21` | path, name, extension, size_bytes, created_at, last_modified |
| `ChunkData` | `shared/schemas.py:31` | job_id, chunk_index, text, start_offset, end_offset |
| `InferredMetadata` | `shared/schemas.py:40` | title, author, page_count, language, summary |
| `EmbeddingResult` | `embedding/domain/embedding_result.py` | vector, job_id, chunk_id |
| `MetadataRecord` | `metadata_storage/domain/entities.py` | job_id, basic, inferred, created_at, updated_at |

**There is no `Query`, no `SearchResult`, no `Candidate` entity.** `retrieval/domain/entities.py` is
an empty stub. All retrieval entities must be created.

### 3.6 Existing interfaces (ports)

`IChunker`, `EmbeddingService`, `MultimodalEmbeddingService`, `IVectorStore`, `MetadataDB`,
`IJobQueue`, `IArtifactBuffer`, `Extractor`, `ITextIndexingEngine`.

`ITextIndexingEngine`'s docstring states the intent plainly: *"Retrieval has its own port for
querying; this port owns the indexing side."* **That retrieval port does not exist yet** —
`retrieval/contracts/search_interface.py` is empty.

### 3.7 Workers and services

| Worker | Responsibility | Runtime |
|---|---|---|
| `DiscoveryProducer` | Walk path, dedupe, enqueue jobs | thread, `apps/worker` |
| `ExtractionWorker` | extract → chunk → buffer | N threads |
| `EmbeddingWorker` | chunks → vectors → buffer | N threads |
| `StorageWorker` | buffers → PostgreSQL + FAISS | N threads |
| `HousekeepingWorker` | cleanup, stuck recovery, retry | timer, `apps/scheduler` |
| `WorkerOrchestrator` | thread lifecycle per stage | — |
| `TextIndexingEngine` | run lifecycle (`start`/`wait`/`stop`/`status`) | — |

**There is no search service, no query worker, and no API process.**

### 3.8 How components interact

```mermaid
sequenceDiagram
    participant DP as DiscoveryProducer
    participant JB as JobsBuffer
    participant EW as ExtractionWorker
    participant CB as ChunksBuffer
    participant MW as EmbeddingWorker
    participant VB as VectorBuffer
    participant SW as StorageWorker
    participant PG as PostgreSQL
    participant FS as FaissStore
    participant HK as Housekeeping

    DP->>JB: save(job, queued_extract)
    EW->>JB: claim_next(queued_extract → extracting)
    EW->>CB: save(chunk text) x N
    EW->>JB: status = queued_embed
    MW->>JB: claim_next(queued_embed → embedding)
    MW->>CB: get_by_job_id()
    MW->>VB: save(vector) x N
    MW->>JB: status = queued_store
    SW->>JB: claim_next(queued_store → storing)
    SW->>PG: upsert_basic + upsert_inferred
    SW->>FS: remove(ids); add(ids, vectors); save()
    SW->>JB: status = done
    HK-->>CB: delete_by_job_id() ⚠ TEXT LOST
    HK-->>VB: delete_by_job_id()
    HK-->>JB: delete_by_job_id()
```

The coupling contract between indexing and retrieval is **exactly one function**: `chunk_vector_id`.
It is the sole bridge between a FAISS hit and the document that produced it — and, as established,
it only works in one direction.

---

## 4. Retrieval Architecture

This section is **prescriptive**. Nothing here exists yet.

### 4.1 Design principles

1. **Ports first.** Every retriever implements one small port so strategies are swappable — required
   by the module constraint *"Retrieval strategies are extensible"*
   ([`docs/components/retrieval.md`](components/retrieval.md)).
2. **Retrieval does not own storage.** It reads FAISS, PostgreSQL, and the chunk store; it never
   writes to them.
3. **One stable public interface.** `ISearchService` is what the API and the agentic layer depend
   on; internal composition may change freely.
4. **Rank-based fusion by default.** See 4.5 for why.
5. **Graceful degradation.** If the sparse index is cold or the dense index empty, the service
   returns what it can rather than failing.

### 4.2 Dense Retrieval

- **Responsibility:** embed the query, run vector similarity search over FAISS, return ranked
  candidates.
- **Inputs:** `query: str`, `top_k: int`, optional metadata filter.
- **Outputs:** `list[RetrievalCandidate]` with `chunk_ref`, `score` (cosine, `[-1,1]`), `rank`,
  `source="dense"`.
- **Dependencies:** `EmbeddingService`, `IVectorStore`, the chunk-ref resolver (Gap B).
- **Why it exists:** captures **semantic** similarity — matches paraphrase and synonym where lexical
  overlap is zero ("how do I cancel my subscription" vs. "terminating a recurring plan").
- **Failure mode to handle:** `EmptyIndexError` on a cold index → return `[]`.

### 4.3 Sparse Retrieval (BM25)

- **Responsibility:** score the query against a lexical inverted index using Okapi BM25.
- **Inputs:** `query: str`, `top_k: int`.
- **Outputs:** `list[RetrievalCandidate]` with `source="sparse"`; BM25 scores are **unbounded and
  corpus-relative**.
- **Dependencies:** a **durable chunk-text corpus** — which does not exist today (Gap A). This is
  the single hardest prerequisite for hybrid retrieval.
- **Why it exists:** dense retrieval is structurally weak on exactly the queries enterprise document
  search receives most — **rare tokens**: error codes (`ERR_EXTRACT_LOCKED_FILE`), invoice numbers,
  person names, filenames, acronyms, API identifiers. A 384-dim embedding compresses these into a
  space where they are nearly indistinguishable; BM25 matches them exactly. Given that OmniFile
  indexes PDFs, DOCX and PPTX — documents dense with identifiers — this is not an optional refinement.

### 4.4 Hybrid Retrieval

- **Responsibility:** run dense and sparse concurrently and merge into one ranking.
- **Inputs:** `query`, `top_k`, per-retriever `candidate_k` (over-fetch, typically `top_k × 4`).
- **Outputs:** one fused `list[RetrievalCandidate]`.
- **Dependencies:** both retrievers + the fusion strategy.
- **Why it exists:** the two methods fail on **disjoint** query classes. Their union recovers
  materially more relevant documents than either alone.

### 4.5 Reciprocal Rank Fusion (RRF)

- **Responsibility:** merge ranked lists using **rank position only**, never raw scores.

  $$\text{RRF}(d) = \sum_{r \in R} \frac{w_r}{k + \text{rank}_r(d)}, \quad k = 60$$

- **Inputs:** N ranked lists, constant `k` (60 is the standard from Cormack et al., 2009), optional
  per-retriever weights.
- **Outputs:** one list ordered by descending RRF score.
- **Dependencies:** none — pure function, trivially unit-testable.
- **Why it exists, and why not score fusion:** cosine similarity lives in `[-1, 1]`; BM25 is
  unbounded and scales with corpus statistics and document length. They are **not on a common
  scale**, and normalising them (min-max, z-score) makes every result depend on the *other* results
  in the batch — the same document scores differently depending on what it was retrieved alongside.
  RRF sidesteps the problem entirely by discarding magnitudes. It is parameter-light, stable, and
  the de facto industry default (Elasticsearch, Weaviate, Azure AI Search all ship it).

  The trade-off is honest: RRF **throws away confidence information**. A document ranked #1 with
  cosine 0.95 and one ranked #1 with cosine 0.35 contribute identically. This is precisely what the
  re-ranker exists to correct.

### 4.6 Optional Re-ranking

- **Responsibility:** re-score the fused top-N with a **cross-encoder** that reads query and chunk
  text jointly.
- **Inputs:** `query`, fused candidates **with resolved text** (typically top 20–50).
- **Outputs:** re-ordered candidates with a calibrated relevance score.
- **Dependencies:** chunk text (Gap A again), a cross-encoder model
  (`cross-encoder/ms-marco-MiniLM-L-6-v2`), and `torch` — already a project dependency.
- **Why it exists:** bi-encoders embed query and document *independently*, so no term-level
  interaction is ever modelled. A cross-encoder attends across both and is substantially more
  accurate — at roughly 50–200 ms for 50 pairs on CPU.
- **Why optional:** that latency is real. It must be behind a config flag and a per-request
  override, disabled by default until measured on our own data.

### 4.7 Search Service

- **Responsibility:** the **single public entry point**. Validates the query, applies filters, runs
  the configured strategy, resolves text and metadata for the survivors, builds citations, returns
  results.
- **Inputs:** `Query(text, top_k, strategy, filters, rerank)`.
- **Outputs:** `list[SearchResult]` — chunk text, score, citation, document metadata.
- **Dependencies:** all of the above.
- **Why it exists:** it keeps the *"public retrieval interface remains stable regardless of internal
  implementation"* constraint enforceable, and it is the only place that performs the expensive
  hydration step (text + metadata lookup) — done **once**, after ranking, for `top_k` items rather
  than for every candidate.

---

## 5. Hybrid Retrieval Flow

```text
                              User Query
                                  │
                                  ▼
                      ┌───────────────────────┐
                      │  Query Validation     │
                      │  + Filter Parsing     │
                      └───────────┬───────────┘
                                  │
              ┌───────────────────┴───────────────────┐
              ▼                                       ▼
      Query Embedding                          Query Tokenization
   (EmbeddingService)                          (lowercase, split)
              │                                       │
              ▼                                       ▼
   ┌────────────────────┐                  ┌────────────────────┐
   │  Dense Retriever   │                  │  Sparse Retriever  │
   │      (FAISS)       │                  │      (BM25)        │
   │  cosine, top 4k    │                  │  Okapi, top 4k     │
   └─────────┬──────────┘                  └─────────┬──────────┘
             │                                       │
             │        ranked list A      ranked list B
             └───────────────────┬───────────────────┘
                                 ▼
                  ┌──────────────────────────────┐
                  │  Reciprocal Rank Fusion      │
                  │  score = Σ w/(60 + rank)     │
                  └──────────────┬───────────────┘
                                 ▼
                  ┌──────────────────────────────┐
                  │  Chunk Text Resolution       │
                  │  (id → job_id, chunk_index)  │
                  └──────────────┬───────────────┘
                                 ▼
                  ┌──────────────────────────────┐
                  │  Optional Re-ranker          │
                  │  (cross-encoder, top 50)     │
                  └──────────────┬───────────────┘
                                 ▼
                  ┌──────────────────────────────┐
                  │  Metadata Hydration          │
                  │  + Citation Building         │
                  └──────────────┬───────────────┘
                                 ▼
                        Final Search Results
```

Same flow as a Mermaid graph:

```mermaid
graph TD
    Q["User Query"] --> V["Validate + parse filters"]
    V --> QE["Query Embedding<br/>EmbeddingService"]
    V --> QT["Query Tokenization"]
    QE --> DR["Dense Retriever<br/>FAISS · cosine · top 4k"]
    QT --> SR["Sparse Retriever<br/>BM25 · top 4k"]
    DR --> RRF["Reciprocal Rank Fusion<br/>k = 60"]
    SR --> RRF
    RRF --> RES["Chunk Text Resolution<br/>⚠ requires chunk store"]
    RES --> RR{"Re-rank<br/>enabled?"}
    RR -->|yes| CE["Cross-Encoder<br/>top 50"]
    RR -->|no| HY["Metadata Hydration"]
    CE --> HY
    HY --> CB["Citation Builder"]
    CB --> OUT["Final Search Results"]

    style RES fill:#fff4d6,stroke:#c90
    style CE fill:#e8f0ff,stroke:#36c
```

### Step-by-step

1. **Validation.** Reject empty/whitespace queries early; clamp `top_k` to a configured maximum so a
   caller cannot request 100,000 results; parse metadata filters.
2. **Query embedding.** One `EmbeddingService` call → a 384-dim float32 vector. The model is already
   resident, so this is ~5–15 ms on CPU. Because `all-MiniLM-L6-v2` is symmetric, no query prefix is
   needed.
3. **Query tokenization.** Lowercase and split for BM25. **The tokenizer used at query time must be
   byte-identical to the one used to build the index** — a mismatch silently destroys recall. Share
   one function; do not duplicate the logic.
4. **Dense retrieval.** `FaissStore.search(vector, candidate_k)`. Vectors are L2-normalised, so inner
   product *is* cosine. Catch `EmptyIndexError` → `[]`.
5. **Sparse retrieval.** Score the query against the BM25 corpus; take `candidate_k`.
   **Over-fetch matters:** if each retriever returns only `top_k`, a document ranked well by one and
   just outside the cut by the other loses the fusion boost that is the entire point of hybrid.
   `candidate_k = top_k × 4` is a sound starting point.

   Steps 4 and 5 are independent and should run **concurrently** — the wall-clock cost of hybrid is
   then `max(dense, sparse)`, not the sum.
6. **Fusion.** Group by chunk reference, sum `w/(60 + rank)` across lists, sort descending. A chunk
   found by *both* retrievers naturally outranks one found by either alone.
7. **Chunk text resolution.** Convert FAISS IDs back to `(job_id, chunk_index)` and load the text.
   **This is the step blocked by Gaps A and B.** Everything upstream works with today's code;
   nothing downstream works without this.
8. **Optional re-ranking.** Cross-encode `(query, chunk_text)` pairs for the top 20–50 and re-sort.
9. **Metadata hydration.** Batch-fetch metadata rows for the distinct `job_id`s in the final set —
   one query, not one per result.
10. **Citation building.** Assemble path, title, page number and character offsets into a citation
    object. Accuracy here is limited by the known offset bug (2.2) and the unpopulated
    `page_number` column (2.2).

---

## 6. Libraries Evaluation

### 6.1 `rank_bm25`

- **What it is:** a small pure-Python implementation of BM25 variants (`BM25Okapi`, `BM25L`,
  `BM25Plus`). Single file, NumPy-backed, no transitive dependencies beyond NumPy.
- **Advantages:** trivially embeddable behind our own port; no framework lock-in; fully in-process
  (no extra service); the algorithm is stable and well understood; small enough to reason about
  completely.
- **Disadvantages:** **in-memory only** — the full tokenized corpus lives in RAM and must be rebuilt
  from scratch to add a document (no incremental updates); no persistence (we must pickle it
  ourselves); no built-in stemming or stopword handling; single-threaded scoring.
- **Maintenance:** stable but **low activity** — effectively feature-complete rather than actively
  developed. Acceptable for an algorithm that has not changed since 1994, but worth noting as a
  supply-chain consideration.
- **Performance:** scoring is O(corpus) per query in NumPy — comfortably sub-100 ms into the low
  hundreds of thousands of chunks; degrades past that. Memory roughly 2–4× the raw corpus text.
- **Fits our architecture:** **yes, strongly.** It is a library, not a framework. It slots behind
  `ISparseRetriever` exactly as FAISS sits behind `IVectorStore` — the same pattern the codebase
  already uses successfully.

### 6.2 LangChain `BM25Retriever`

- **What it is:** a `langchain_community` wrapper around `rank_bm25` conforming to LangChain's
  `BaseRetriever`.
- **Advantages:** less boilerplate; already available (`langchain-community` is in
  [`pyproject.toml`](../pyproject.toml)); composes with other LangChain retrievers.
- **Disadvantages:** it forces LangChain's `Document` type through our domain layer — a direct
  violation of the ports-and-adapters discipline the codebase maintains deliberately. It offers no
  algorithmic capability beyond `rank_bm25` (it *is* `rank_bm25` underneath), so we pay an
  abstraction and dependency cost for zero functional gain. `langchain_community` has a broad,
  fast-moving surface and a history of breaking reorganisations.
- **Maintenance:** very actively developed — which cuts both ways; churn in `langchain_community` is
  a real upgrade cost.
- **Performance:** identical to `rank_bm25` plus a thin wrapper.
- **Fits our architecture:** **no.** Note the precedent already set: the project uses LangChain for
  *text splitting* ([`chunker.py:1`](../omnifile/modules/chunker/infrastructure/chunker.py:1)) — a
  leaf utility hidden behind `IChunker` — but wrote its own 482-line FAISS adapter rather than using
  `langchain_community.vectorstores.FAISS`. That is the correct instinct, and retrieval should
  follow it.

### 6.3 LangChain `EnsembleRetriever`

- **What it is:** a LangChain component that runs multiple retrievers and fuses them with RRF.
- **Advantages:** hybrid + RRF out of the box; well-tested fusion.
- **Disadvantages:** it wants to **own the orchestration layer** — precisely the layer where our
  product logic lives (metadata filtering, chunk-ref resolution, citation building, graceful
  degradation on an empty index). Its RRF weighting is coarse, and customising fusion means fighting
  the abstraction. It would pull LangChain types into `retrieval/application/`, the most
  domain-specific code we own. And the component it replaces — RRF — is **roughly 25 lines of pure
  Python** with no dependencies.
- **Maintenance:** active, with the same churn caveat.
- **Performance:** adequate; concurrency behaviour is not under our control.
- **Fits our architecture:** **no.** Adopting a framework to avoid writing 25 lines is a poor trade
  when it costs control of the layer we most need to control.

### 6.4 Other options considered

| Option | Assessment |
|---|---|
| **PostgreSQL FTS** (`tsvector` + `ts_rank_cd`) | Genuinely attractive **if** chunks land in PostgreSQL (which Gap A requires anyway). Persistent, incremental, transactional, GIN-indexed, scales to millions of rows, zero new dependencies, and PostgreSQL is **already deployed**. Caveat: `ts_rank_cd` is *not* BM25 — no document-length normalisation, weaker ranking. Strong medium-term candidate; see 6.5. |
| **`bm25s`** | Newer, sparse-matrix BM25; substantially faster than `rank_bm25` with memory-mapped persistence. Compelling on paper, but younger and less battle-tested. Worth revisiting at scale. |
| **Elasticsearch / OpenSearch** | True BM25, distributed, mature. Adds a **major operational dependency** — a JVM cluster to deploy, secure, monitor and back up. Unjustifiable for a system whose vector index is a single flat file. |
| **Qdrant / Weaviate / Milvus** | Built-in hybrid search, but replacing the working `FaissStore` is out of scope and would discard the most mature component in the repo. |

### 6.5 Recommendation

> **Adopt `rank_bm25` behind a project-owned `ISparseRetriever` port. Implement RRF ourselves.
> Do not adopt `EnsembleRetriever` or LangChain's `BM25Retriever`.**

Rationale:

1. **Architectural consistency.** The repository has a clear, deliberate, well-executed pattern:
   third-party libraries live in `infrastructure/` behind an ABC. `rank_bm25` fits it perfectly;
   `EnsembleRetriever` inverts it.
2. **RRF is not worth a framework.** ~25 lines, no dependencies, exhaustively unit-testable.
3. **Control where it matters.** Concurrency, degradation, filtering and citation logic stay ours.
4. **Reversibility.** Because BM25 sits behind a port, migrating to PostgreSQL FTS or `bm25s` later
   is a new adapter class — not a refactor. This is the decisive point: it makes the choice cheap to
   revisit.

**Planned evolution.** Start with `rank_bm25` (in-memory, rebuilt at startup) to prove hybrid
retrieval works and to gather relevance data. Once chunks are persisted in PostgreSQL (required by
Gap A regardless), evaluate a **`PostgresFtsRetriever`** implementing the same port — it removes the
rebuild-on-startup cost and the RAM ceiling. Decide with measurements, not in advance.

---

## 7. Required Changes

### 7.1 Changes inside the Retrieval module

All files below are new or currently empty stubs. This work is fully owned by the retrieval team.

```
omnifile/modules/retrieval/
├── contracts/
│   ├── search_interface.py     [FILL STUB]  ISearchService, IRetriever,
│   │                                        ISparseRetriever, IFusionStrategy, IReranker
│   └── chunk_reader.py         [NEW]        IChunkReader — read-only port for chunk text
├── domain/
│   ├── entities.py             [FILL STUB]  Query, ChunkRef, RetrievalCandidate,
│   │                                        SearchResult, Citation, SearchStrategy(enum)
│   └── fusion.py               [NEW]        reciprocal_rank_fusion() — pure function
├── application/
│   ├── dense_retriever.py      [NEW]        DenseRetriever
│   ├── sparse_retriever.py     [NEW]        BM25Retriever (our own)
│   ├── hybrid_retriever.py     [NEW]        HybridRetriever (concurrent fan-out)
│   ├── search_services.py      [FILL STUB]  SearchService — public entry point
│   ├── reranker.py             [FILL STUB]  CrossEncoderReranker + NoOpReranker
│   ├── citation_builder.py     [FILL STUB]  CitationBuilder
│   └── factory.py              [NEW]        build_search_service() composition root
└── infrastructure/             [NEW DIR]
    ├── rank_bm25_index.py      [NEW]        rank_bm25 adapter + persistence
    └── tokenizer.py            [NEW]        shared index/query tokenizer
```

Plus `omnifile/config/retrieval.py` — `RetrievalConfig` (`default_top_k`, `max_top_k`,
`candidate_multiplier`, `rrf_k`, `dense_weight`, `sparse_weight`, `rerank_enabled`,
`rerank_model_name`, `rerank_candidates`, `bm25_index_path`), following the existing
`config/worker.py` pattern.

### 7.2 Changes outside the Retrieval module

Five changes are required outside the module. **None are implemented here.** Each is stated with its
justification, the problem it solves, and alternatives.

---

#### Change 1 — Persist chunk text durably ⚠ **BLOCKING**

**Why:** Gap A. Chunk text exists only in `chunks_buffer` and is deleted by
[`housekeeping.py:145`](../omnifile/modules/text_indexing/application/housekeeping.py:145) after a
job completes.

**Problem it solves:** without durable chunk text there is **no snippet to return, no corpus for
BM25, no input for the re-ranker, and no citation**. Retrieval cannot ship in any form.

**Alternatives:**

| Option | Assessment |
|---|---|
| **A. New `chunks` table in PostgreSQL, written by `StorageWorker`** | **Recommended.** Consistent with the existing persistence boundary (permanent data → PostgreSQL); transactional alongside metadata; enables Change 2 and a future FTS retriever for free. Cost: a schema migration and one added write per job. |
| B. Stop housekeeping from deleting chunks | Rejected. Turns the *transient buffer* into permanent storage, violating the buffer's stated purpose, and grows an unbounded SQLite file that was designed to stay bounded. |
| C. Re-extract documents at query time | Rejected. Query-time latency of seconds; breaks if the source file has moved or been deleted. |
| D. Store text in FAISS metadata sidecar | Rejected. `FaissStore`'s `metadata.json` holds index-level config, not per-vector payloads; it is rewritten wholesale on every save. |

**Owner:** the indexing/storage team. Touches `metadata_storage/infrastructure/schema.py`,
`metadata_storage/contracts/metadata_db.py`, and `text_indexing/application/stage_workers.py`.

---

#### Change 2 — Store the vector-ID → chunk mapping ⚠ **BLOCKING**

**Why:** Gap B. `chunk_vector_id` is a blake2b digest — deterministic forward, non-invertible.

**Problem it solves:** FAISS `search()` returns int64 IDs that currently **resolve to nothing**. The
`IVectorStore` docstring already identifies this as unfinished integration work.

**Alternatives:**

| Option | Assessment |
|---|---|
| **A. `vector_id BIGINT` column on the new `chunks` table, unique-indexed** | **Recommended.** Falls out of Change 1 at essentially zero extra cost. `StorageWorker` already computes the id at [`stage_workers.py:371`](../omnifile/modules/text_indexing/application/stage_workers.py:371) — it simply persists it. Resolution becomes one indexed batch `SELECT ... WHERE vector_id = ANY(...)`. |
| B. Sequential IDs + separate mapping table | Rejected. Sequential IDs require a global counter — contention across concurrent `StorageWorker` threads, and no longer idempotent on re-index (the current hash scheme deliberately *is*: re-indexing overwrites rather than duplicates). |
| C. Separate id-map file next to the FAISS index | Rejected. A second file to keep atomically consistent with both PostgreSQL and the index; three-way consistency for no benefit over option A. |

**Owner:** shared. Note the collision consideration: a 63-bit space holds ~10⁹ chunks before birthday
collisions become non-negligible — fine for the foreseeable future, but a **unique constraint on
`vector_id` should be added so a collision fails loudly** rather than silently corrupting results.

---

#### Change 3 — Add `embed_query` to `EmbeddingService`

**Why:** the current contract is document-shaped — `embed(chunks: list[dict], job_id: str)` requires
a `job_id` and chunk dicts (3.2). A search query has neither.

**Problem it solves:** avoids retrieval fabricating a synthetic `job_id` such as `"__query__"` to
satisfy an interface that was not designed for it — a leak of indexing concerns into retrieval.

**Alternatives:**

| Option | Assessment |
|---|---|
| **A. Add `embed_query(text: str) -> list[float]` to the ABC** | **Recommended.** Small, honest, expresses real intent. Also the natural place for an asymmetric model's query prefix later (Section 9). Cost: every `EmbeddingService` implementation and test fake must be updated. |
| B. Retrieval-local adapter wrapping the existing method | Acceptable stopgap; keeps the change inside retrieval at the cost of a permanent workaround. Viable if Change 3 cannot be scheduled early. |
| C. Retrieval calls `SentenceTransformer` directly | Rejected. Bypasses the port and risks model/dimension divergence from the index. |

**Owner:** the embedding team.

---

#### Change 4 — Add batch metadata fetch to `MetadataDB`

**Why:** `MetadataDB` exposes only `get_by_job_id` (3.4), and `PostgresMetadataDB._connect()` opens a
new connection per call with no pooling.

**Problem it solves:** an N+1 query pattern on every search. 50 results across 30 documents → 30
sequential round trips, each with connection setup — plausibly tens of milliseconds added to every
query, growing linearly with `top_k`.

**Alternatives:** add `get_by_job_ids(ids: list[str]) -> dict[str, MetadataRecord]` **(recommended)**;
or add a connection pool (helps, does not remove the N+1); or cache in retrieval (adds an invalidation
problem). Options are complementary — the batch method is the one that removes the root cause.

**Owner:** the metadata-storage team.

---

#### Change 5 — Build the API layer

**Why:** `apps/api/` is entirely stubs (2.3). Retrieval has no caller.

**Problem it solves:** exposes search to users and to the agentic layer.

**Note:** this is a **parallel workstream, not a retrieval blocker**. `SearchService` should be
built and tested independently of any HTTP surface; the API is a thin adapter over it. Section 8
sequences it last deliberately.

---

## 8. Implementation Roadmap

Eight steps. **Steps 0a and 0b are hard prerequisites** — steps 1+ cannot be completed without them.

```mermaid
gantt
    title Retrieval Implementation Sequence
    dateFormat X
    axisFormat %s
    section Prerequisites
    0a Chunk persistence (BLOCKING)   :crit, s0a, 0, 3
    0b Vector-ID mapping (BLOCKING)   :crit, s0b, 2, 2
    section Core
    1 Domain + contracts              :s1, 0, 2
    2 Dense retriever                 :s2, 4, 2
    3 BM25 sparse retriever           :s3, 4, 3
    4 RRF fusion                      :s4, 6, 1
    5 Hybrid retriever                :s5, 7, 2
    section Service
    6 Search service + citations      :s6, 9, 3
    7 Re-ranker (optional)            :s7, 12, 2
    8 API endpoint                    :s8, 12, 3
```

---

**Step 0a — Persist chunk text** *(outside retrieval; blocking)*
Create: PostgreSQL `chunks` DDL. Modify: `metadata_storage/infrastructure/schema.py`,
`contracts/metadata_db.py`, `infrastructure/postgres.py`,
`text_indexing/application/stage_workers.py` (`StorageWorker._persist_chunks`).
Tests: chunks survive a full `StorageWorker` run **and** a subsequent `HousekeepingWorker.sweep`;
re-index is idempotent.
Depends on: nothing. **Done when:** chunk text is retrievable by `(job_id, chunk_index)` after
housekeeping has pruned the buffers.

**Step 0b — Persist the vector-ID mapping** *(outside retrieval; blocking)*
Modify: the `chunks` DDL (add `vector_id BIGINT UNIQUE`), `StorageWorker._persist_vectors`.
Add: `get_chunks_by_vector_ids(ids: list[int])`.
Tests: every FAISS ID resolves to exactly one chunk; unknown IDs are skipped, not fatal; the unique
constraint rejects a forced collision.
Depends on: 0a. **Done when:** an arbitrary FAISS search result can be resolved to its source text.

**Step 1 — Domain entities and contracts** *(inside retrieval)*
Create/fill: `domain/entities.py`, `contracts/search_interface.py`, `contracts/chunk_reader.py`,
`config/retrieval.py`.
Tests: entity construction, validation, defaults.
Depends on: nothing — **can start immediately, in parallel with 0a/0b.**
**Done when:** ABCs are defined and every entity is unit-tested. No I/O in this layer.

**Step 2 — Dense retriever**
Create: `application/dense_retriever.py`. Modify: `embedding/contracts/embedding_service.py`
(Change 3).
Tests: known-vector retrieval with a fake store; `EmptyIndexError` → `[]`; `top_k` clamping; ranks
are contiguous from 1.
Depends on: 1, 0b, Change 3. **Done when:** a text query returns ranked chunk references from a real
FAISS index.

**Step 3 — Sparse retriever (BM25)**
Create: `infrastructure/tokenizer.py`, `infrastructure/rank_bm25_index.py`,
`application/sparse_retriever.py`. Modify: `pyproject.toml` (add `rank_bm25`).
Tests: exact rare-token match outranks semantic near-misses; identical tokenization at index and
query time; empty-corpus → `[]`; index save/load round-trip.
Depends on: 1, 0a. **Done when:** a query for a rare identifier returns the correct chunk, and the
index survives a process restart.

**Step 4 — RRF fusion**
Create: `domain/fusion.py`.
Tests: known-input fixture from the RRF paper; a doc in both lists outranks a doc in one; weights
apply correctly; empty and single-list inputs; deterministic tie-breaking.
Depends on: 1. **Done when:** the function is pure, dependency-free, and 100% branch-covered.

**Step 5 — Hybrid retriever**
Create: `application/hybrid_retriever.py`.
Tests: both retrievers invoked; over-fetch multiplier respected; **one retriever failing does not
fail the request**; concurrent execution verified.
Depends on: 2, 3, 4. **Done when:** hybrid returns strictly better results than either retriever
alone on a fixed evaluation set.

**Step 6 — Search service, chunk reader, citations**
Create: `application/factory.py`; fill `search_services.py`, `citation_builder.py`; implement
`IChunkReader` over the Step 0a store. Modify: `metadata_storage` (Change 4 batch fetch).
Tests: end-to-end index-then-search integration; metadata filters; text and citations resolve
correctly; batch hydration issues **one** metadata query.
Depends on: 5, 0a, 0b, Change 4. **Done when:** `SearchService.search(Query(...))` returns fully
hydrated results with citations against a real index.

**Step 7 — Optional re-ranker**
Fill: `application/reranker.py` (`CrossEncoderReranker` + `NoOpReranker`). Modify: `pyproject.toml`
if a pinned model is added.
Tests: ordering changes measurably; `NoOpReranker` is a strict identity; **disabled by default**;
latency measured and recorded.
Depends on: 6. **Done when:** re-ranking is toggleable per request and its latency cost is documented
with real numbers.

**Step 8 — API endpoint**
Fill: `apps/api/main.py`, `dependencies.py`, `routes/search.py`, `config/api.py`.
Tests: request/response contract, validation errors, `top_k` bounds, health endpoint backed by
`FaissStore.health_check()`.
Depends on: 6. **Done when:** `POST /search` returns results end-to-end.

---

## 9. Risks and Design Decisions

### Architectural risks

| Risk | Impact | Mitigation |
|---|---|---|
| **Chunk persistence not scheduled** | Retrieval cannot ship at all | Escalate now. Steps 0a/0b are on the critical path and are owned outside this team. |
| **Vector-ID collision** | Silent wrong results | Unique constraint on `vector_id` (Change 2) so collisions fail loudly. |
| **Embedding model changed without re-index** | Silently degraded relevance | `FaissStore` already warns on model mismatch ([`:206`](../omnifile/modules/storage/infrastructure/vectore_store_repo.py:206)) — **promote this to a hard failure** for search. |
| **BM25 and FAISS drift out of sync** | Sparse misses recently indexed docs | Rebuild BM25 from the same durable chunk store FAISS is fed from; treat divergence as a monitored invariant. |
| **Tokenizer divergence index vs. query** | Severe, silent recall loss | One shared tokenizer module; a test asserting both paths call it. |
| **Retrieval quality unmeasured** | Tuning becomes guesswork | Build a small golden query set **before** Step 5, so hybrid's benefit is demonstrated, not assumed. |

### Scalability

- **`IndexFlatIP` is exhaustive** — exact, O(N·d) per query. At 384 dims: ~100k vectors ≈ 150 MB and
  single-digit ms; ~1M ≈ 1.5 GB and tens of ms; beyond that, migrate to `IndexIVFFlat` or `IndexHNSWFlat`
  (approximate — trades exactness for sub-linear search). The `IVectorStore` port makes this a
  contained change.
- **`rank_bm25` is in-memory and rebuild-only.** RAM grows with the corpus and startup cost grows
  linearly. This is the main reason to plan the PostgreSQL FTS adapter (6.5).
- **Single-process assumption.** `FaissStore` is thread-safe but not multi-process; the index is one
  file. Horizontal scaling requires either read replicas over a shared read-only index or a
  networked vector database.
- **No connection pooling** in `PostgresMetadataDB` — a per-request connection cost that will show up
  under concurrent search load before it shows up anywhere else.

### Performance

Rough per-query budget at ~100k chunks on CPU, to be **replaced with measurements**:

| Stage | Estimate |
|---|---|
| Query embedding | 5–15 ms |
| Dense search (flat) | 5–20 ms |
| BM25 scoring | 10–50 ms |
| RRF | <1 ms |
| Chunk + metadata hydration | 5–20 ms (batched) |
| **Subtotal (no re-rank)** | **~25–105 ms** |
| Cross-encoder re-rank (50 pairs) | +50–200 ms |

Key decisions: run dense and sparse **concurrently** (cost = max, not sum); hydrate **after**
ranking, for `top_k` only; keep re-ranking **off by default**.

### Design decisions recorded

1. **RRF over score fusion** — cosine and BM25 are not on a common scale; normalisation makes results
   batch-dependent (4.5).
2. **Own the BM25 adapter rather than adopt `EnsembleRetriever`** — consistent with the existing FAISS
   precedent; keeps orchestration ours (6.5).
3. **Re-ranking optional and off by default** — its latency cost is real and must be justified with
   our own data (4.6).
4. **Chunks to PostgreSQL, not an extended buffer** — preserves the transient/permanent boundary the
   architecture already draws (7.2, Change 1).
5. **Keep the hash-based vector ID** — it is idempotent under re-index, which sequential IDs are not
   (7.2, Change 2).

### Future improvements

- Query expansion / multi-query retrieval
- Approximate FAISS index (IVF/HNSW) at scale
- PostgreSQL FTS sparse adapter replacing `rank_bm25`
- Result caching for repeated queries
- Multimodal retrieval — the CLIP adapters already exist and are unused
- **Fix `_find_offset`** ([`chunker.py:35`](../omnifile/modules/chunker/infrastructure/chunker.py:35)):
  the current `full_text.index(chunk)` returns the first occurrence and `-1` on failure, so citation
  offsets are unreliable for any document with repeated text. A running-cursor search fixes it.
- **Populate `page_number` / `section_title`** — columns exist, are never written, and would
  meaningfully improve citations.
- Relevance feedback and click-through logging

---

## 10. Final Recommendation

**Recommended architecture: hybrid dense + sparse retrieval, fused with Reciprocal Rank Fusion,
with an optional cross-encoder re-ranker, exposed through a single `SearchService` port.**

Concretely:

- **Dense:** the existing `FaissStore` (`IndexFlatIP`, cosine) — no changes required.
- **Sparse:** `rank_bm25` behind a project-owned `ISparseRetriever` port.
- **Fusion:** RRF (`k=60`), implemented in-house as a pure function.
- **Re-rank:** cross-encoder, config-gated, **off by default**.
- **Entry point:** `ISearchService` — the only interface the API and agentic layer depend on.

### Why this is right for a production system

1. **It matches the corpus.** OmniFile indexes PDFs, DOCX and PPTX — documents dense with identifiers,
   error codes, names and part numbers. Dense retrieval is structurally weak on exactly those tokens;
   BM25 is exact on them. Hybrid is not a refinement here, it is a requirement.
2. **It preserves the architecture that already works.** Each retriever hides one library behind one
   ABC — the same pattern that made `FaissStore` swappable and testable. Swapping `rank_bm25` for
   PostgreSQL FTS later is a new class, not a refactor.
3. **It is testable at every layer.** RRF is a pure function. Each retriever is testable against a
   fake store. `SearchService` is testable with fake retrievers. No test needs a running HTTP server.
4. **It degrades gracefully.** An empty FAISS index or a cold BM25 corpus returns fewer results, not
   an error — matching the defensive posture the pipeline already takes toward failure.
5. **It is honest about cost.** The expensive component (re-ranking) is optional and measured, not
   assumed.
6. **Its risks are contained.** The one irreversible decision — the shape of the persisted chunk
   record — is made in PostgreSQL, where migrations are routine.

### The critical path

> **Retrieval cannot be implemented until chunk text is durably persisted and FAISS IDs are
> resolvable back to chunks (Gaps A and B, Steps 0a and 0b).**
>
> Today, a fully indexed corpus retains only float vectors and one metadata row per file. Search
> would return opaque integers that resolve to nothing.
>
> Both fixes live **outside** the retrieval module and are therefore **outside this team's control**.
> They should be prioritised and assigned before retrieval implementation begins. Step 1 (domain
> entities and contracts) has no dependencies and can proceed in parallel.

---

**Prepared by:** Retrieval/RAG architecture review
**Next action:** team review of Section 7.2 (changes outside the retrieval module), then owner
assignment for Steps 0a and 0b.
