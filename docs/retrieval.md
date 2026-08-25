# Retrieval (as built)

How search works in OmniFile today: hybrid dense + sparse retrieval, fused with Reciprocal Rank
Fusion, resolved back to citable text through the permanent chunk store.

This document describes **what is in the tree**. For the design rationale that led here — why
hybrid, why RRF, why chunk text must be stored — see [`retrieval_design.md`](retrieval_design.md),
which predates integration and differs in its storage-layer proposal.

---

## Why a chunk store exists at all

A vector search returns `int64` vector ids and nothing else. Those ids are produced by
`chunk_vector_id(job_id, chunk_index)` — a **blake2b hash**, which is one-way. Given a search hit
you cannot recover which job or chunk it came from, and the `vectors` table stores no payload
alongside the embedding.

Chunk text used to live only in `chunks_buffer` (a transient buffer table), which housekeeping deletes
after its retention window. So once buffers were cleaned there was **no way to cite a result** —
the id could not be resolved and the text no longer existed anywhere.

The permanent `chunks` table closes that gap. It is the only route from a vector id back to text.

## The stores

| Store | Holds | Grain |
|---|---|---|
| PostgreSQL `vectors` (`PgVectorStore`, pgvector) | vectors, keyed by `vector_id` | one row per chunk |
| PostgreSQL `chunks` (`ChunkStore`) | chunk text + location | one row per chunk |
| PostgreSQL `metadata` (`MetadataDB`) | file-level metadata | one row per **file** |

`chunks` and `metadata` are separate tables because they are different grains — one file has many
chunks. `chunks.job_id` is a foreign key to `metadata.job_id` with `ON DELETE CASCADE`, so deleting
a file's metadata removes its chunks automatically.

DDL lives in [`shared/postgres_init.py`](../omnifile/modules/shared/postgres_init.py), alongside
`buffers_init.py` which does the same job for the transient buffer tables (also PostgreSQL).

```sql
CREATE TABLE IF NOT EXISTS chunks (
    vector_id     BIGINT PRIMARY KEY,          -- the vector's id in the `vectors` (pgvector) table
    job_id        TEXT NOT NULL REFERENCES metadata(job_id) ON DELETE CASCADE,
    image_index   INTEGER NOT NULL DEFAULT -1,  -- -1 = document text; >= 0 = the m-th image's text
    chunk_index   INTEGER NOT NULL,
    source_kind   TEXT NOT NULL DEFAULT 'text', -- 'text' | 'image'
    text          TEXT NOT NULL,
    page_number   INTEGER,
    section_title TEXT,
    start_offset  INTEGER,
    end_offset    INTEGER,
    created_at    TIMESTAMPTZ NOT NULL,
    UNIQUE (job_id, image_index, chunk_index)
);
```

`image_index` / `source_kind` distinguish a document's own text from text derived from one of its
images (via the VLM) — see [`docs/image_indexing.md`](image_indexing.md). A chunk is keyed by
`(job_id, image_index, chunk_index)`, not just `(job_id, chunk_index)`, so a document's text and
its images' text can coexist under one job without their indices colliding.

### The `ChunkStore` port

`ChunkStore` is deliberately **separate** from `MetadataDB` rather than adding chunk methods to it —
the two hold different grains of data, and the codebase already applies that Interface-Segregation
split (`IJobQueue` / `IArtifactBuffer`).

| Method | Used by |
|---|---|
| `save_many(records)` | `StorageWorker`, on commit. Upserts on `vector_id`, so re-indexing is idempotent |
| `get_by_vector_ids(ids)` | search — resolves hits to citable text in one batched query |
| `get_all()` | BM25 — builds the sparse corpus |
| `get_vector_ids_by_job(job_id)` | cleanup — the **exact** ids a job owns |
| `delete_by_job_id(job_id)` | cleanup |

`get_vector_ids_by_job` is what makes superseded-version cleanup exact: because the mapping is
stored, there is no need to infer ids from a chunk count and no assumption that chunk indices are
contiguous.

## The write path

`StorageWorker.run_once` persists in this order, and the order matters:

```
_persist_metadata(job_id)   # FK parent — must exist first
_persist_chunks(job_id)     # durable, citable text keyed by vector_id
_persist_vectors(job_id)    # pgvector
```

Chunk rows and vectors are keyed by the same `chunk_vector_id(job_id, chunk_index)`, so the
two can never disagree about which id belongs to which chunk.

## The read path

```
Query(text, top_k, strategy)
        │
        ├── DenseRetriever   embed query → pgvector search      → candidates
        └── BM25Retriever    tokenize → BM25 over the corpus   → candidates
                    │
              reciprocal_rank_fusion(...)        (hybrid only)
                    │
        ChunkStore.get_by_vector_ids(...)        one batched query
                    │
              list[SearchResult]                 text + provenance
```

**Dense and sparse run concurrently** in a `ThreadPoolExecutor`, so hybrid costs
`max(dense, sparse)` rather than their sum.

**A failing retriever degrades the result set, it never fails the query** — an exception in one
retriever is logged and that retriever contributes nothing.

**Resolution is one batched query**, and only for the final page of results — never for the full
candidate set.

### File/folder-scoped search (Ask attachments)

`Query.job_ids` (optional, `None` by default) restricts a search to a specific set of
already-indexed files/folders — the backing mechanism for Ask's "attach files/folders" feature.
A folder is expanded to its member job_ids by the caller (`POST /ask/scope/resolve`, via
`MetadataDB.list_job_ids_by_path_prefix` — no new file-tracking concept).

```
Query(text, top_k, job_ids=["job-a", "job-b"])
        │
  HybridSearchService._resolve_scope(job_ids)
        │  ChunkStore.get_vector_ids_by_jobs(job_ids) -> allowed_vector_ids
        │
        ├── DenseRetriever.retrieve(..., allowed_vector_ids)   SQL WHERE vector_id = ANY(...)
        └── BM25Retriever.retrieve(..., allowed_vector_ids)    filters candidates pre-sort
                    │
              reciprocal_rank_fusion(...)
```

**Filtered before fusion, not after.** `source_type` filtering (above) resolves the whole
over-fetched candidate pool and filters post-fusion, which is fine for a filter that only ever
narrows a large pool. Scope filtering doesn't reuse that pattern: a narrow scope (one or two
files) can be smaller than `candidate_k`, and filtering after RRF would let out-of-scope chunks
occupy ranking slots a real in-scope match needed to survive the `top_k` cut. Both retrievers
apply `allowed_vector_ids` themselves, before their own top-k slice, so a scoped search sees only
in-scope candidates from the start.

**Scope + zero results never falls back to the unscoped index.** `HybridSearchService.search`
returns `[]` immediately once `job_ids` is set and resolves to no vector ids (or retrieval itself
returns nothing) — this is what lets `AnswerService` tell "the attached files don't answer this"
apart from "nothing is indexed at all". `AnswerService`'s empty-retrieval refusal is unconditional
regardless of scope (see `docs/CHANGELOG.md`'s grounding-hardening entry); a scope just changes the
refusal's wording, and — when the scope does return something — selects `PromptBuilder`'s scoped
system-prompt variant, which names the attachment explicitly.

**`job_ids=[]` is a real, deliberate scope, not the same as `job_ids=None`.** Every attachment a
user picks can turn out unindexed (`/ask/scope/resolve` resolves it to `jobIds: []`), and the
union of every attached item's job_ids can therefore legitimately be an empty list — distinct
from *no attachment at all* (`None`). `Query` accepts `[]` here (unlike every other optional list
field on the dataclass, which rejects an empty list as ambiguous) precisely so this case resolves
to zero vector ids and refuses with the scope-specific wording
(`RagAnswerer._scope_refusal_text`, `is not None` — not a truthy check — selects it), rather
than being rejected outright (a real bug, found live: it used to raise `ValueError` deep inside
`HybridSearchService.search()`, crashing the whole `/ask` stream with no error frame) or
silently treated as unscoped by the frontend collapsing it to `undefined` (a real leak, also found
live: Ask would then search the *entire* index and answer from documents the user never attached,
prefixed misleadingly with "The attached content describes..."). See
`omnifile/apps/ui/src/features/ask/hooks/use-ask.ts` — the frontend computes `scopeJobIds` as
`undefined` only when `attachments.length === 0`; any attachment at all, indexed or not, produces
a real (possibly empty) array.

**Indexing an attachment that turns out unindexed.** `/ask/scope/resolve`'s per-item `isFolder` is
also used for this: a path that doesn't match any indexed file's `path_normalized` is checked
against the real filesystem (`Path(raw_path).is_file()`) before falling back to a folder-prefix
search — a real, unindexed *file* must report `isFolder: false`, not default to `true` the way it
used to (found live) — since the desktop UI's "Index this file"/"Index this folder" action on a
`docCount === 0` attachment (`attachments-store.ts`'s `indexAttachment`) needs the right one to
show the right copy and, for a folder, make clear indexing is recursive over every supported file
inside it. `indexAttachment` also registers/updates a real Library source for the path it indexes
(`beginIndexingSource`, shared with `use-library.ts`) — see this file's "Settings: search mode and
reranking" section for the unrelated retrieval-config settings, and `SETTINGS_ARCHITECTURE.md` /
`docs/CHANGELOG.md`'s "Files/folders indexed from Ask now show up as real Library sources" entry
for that integration's own design.

**Path identity between `resolve_scope` and discovery must match exactly, or a real success looks
like a permanent failure.** `File_Discoverer.discover_path` calls `Path(path).resolve()` before
storing anything — every `metadata.path`/`path_normalized` is the CANONICAL form (true on-disk
case, `.`/`..` collapsed, symlinks/junctions/reparse points followed), never the raw string a
client happened to send. `resolve_scope` must resolve its own query path the same way before
either lookup (the exact-file match and the folder-prefix match), or a file/folder reached through
a path `.resolve()` would change — a case difference, a mapped drive, a OneDrive-style reparse
point — indexes successfully and then **never** resolves as indexed again: not a timing race (no
amount of polling or retrying fixes it), because the two sides are comparing two different,
permanently mismatched strings for the same file. Found live via Ask's "Index file" action: the
attachment's own chip silently stayed on "not indexed" after a genuinely successful index, with no
error, until removed and re-picked through a route that happened to hand back an already-canonical
path. See `test_ask_scope_route.py`'s `test_an_unresolved_file_path_still_matches_its_resolved_stored_identity`
/ `..._folder_path_...` for a repro that isolates this from ordinary case-insensitivity (both use a
`..` traversal, which lowercasing alone could never fix).

**A run that finishes with the attachment still unindexed isn't automatically "never tried."**
`indexAttachment` used to treat "resolve came back empty after the run drained" as identical to
"nothing has been attempted yet" — silently re-offering the same "Index file"/"Index folder"
button with no indication a real attempt just failed. It now checks `GET /index/status`'s
`failedFiles` (attributed by path prefix, `begin-indexing.ts`'s `failuresUnder` — the same
attribution `use-library.ts`'s own poll loop already relies on, since the backend has no
per-run/per-source concept of "these failures belong to that request") and surfaces a genuine
failure as the chip's `error` state instead. A folder where *some* files failed but others
succeeded is untouched by this — it keeps `indexAttachment`'s existing "resolved" state with its
real (partial) `docCount`, matching Library's own partial-success handling, since only-just-failed
and never-attempted are the two states that were actually indistinguishable before.

### Custom Search Filters (Search's extensible filter system)

Search can filter on more than one criterion at once — file type, file size, date modified, date
indexed, and folder today, designed to grow without touching the API shape for each new one. This
generalizes an earlier file-extension-only filter (`Query.extensions`, now removed) into a single
mechanism: `Query.filters: list[FilterClause] | None`, where each `FilterClause(field, operator,
value)` is validated against a closed, server-defined registry rather than accepting an arbitrary
caller-supplied field name.

**The registry — `modules/retrieval/domain/filter_registry.py`'s `FILTER_REGISTRY`.** The single
source of truth for what's filterable: each `FilterFieldSpec` names a field (`"extension"`,
`"size_bytes"`, `"last_modified"`, `"indexed_at"`, `"folder"`, `"source_type"`), its value type
(`string_enum` / `integer` / `datetime` / `path_prefix`), which operators it allows (`in` / `eq` /
`gte` / `lte` / `between` / `prefix`), and — for enumerable fields — an `options_resolver` that
produces its legal values. Adding a new filterable field is one registry entry, not a new query
param, `Query` field, and `MetadataDB` method the way the extension-only version was built.

**Why a closed registry, not "any field the caller names":** a clause's `field` ultimately
selects a column in a SQL `WHERE` clause (`PostgresMetadataDB.list_job_ids_matching`). Letting an
external caller's raw string choose that column would be the same shape of mistake
`agentic/domain/path_safety.py`'s `validate_move` exists to prevent for filesystem paths — never
let untyped external input reach a real operation directly. `FilterClause.__post_init__`
(`modules/shared/schemas.py`) validates every clause against `FILTER_REGISTRY` at construction
time (unknown field, disallowed operator for that field, or a malformed value shape for the
operator — non-empty list for `in`, an ordered 2-tuple for `between`, a scalar otherwise — all
raise `ValueError`). `_FILTER_COLUMN_BY_FIELD` in `postgres.py` is a *second*, independent
whitelist mapping a validated field to its real column — the clause's `field` string never
becomes part of the SQL string itself.

```
Query(text, top_k, filters=[FilterClause("extension", "in", ["pdf", "docx"]),
                             FilterClause("size_bytes", "lte", 5_000_000)])
        │
  HybridSearchService._resolve_filters(filters)
        │  MetadataDB.list_job_ids_matching(filters) -> job_ids   (one WHERE, all clauses ANDed)
        │  ChunkStore.get_vector_ids_by_jobs(job_ids) -> allowed_vector_ids
        │
        ├── DenseRetriever.retrieve(..., allowed_vector_ids)
        └── BM25Retriever.retrieve(..., allowed_vector_ids)
                    │
              reciprocal_rank_fusion(...)
```

Resolves the same way `job_ids` scoping does — and for the same reason: extension/size/dates/
folder are all known per-file, up front, in the permanent `metadata` table, so it's cheap to
resolve every clause together (one `WHERE ... AND ... AND ...`) to a `job_id` set, then a
`vector_id` set, **before** retrieval/fusion, rather than filtering the fused result post-hoc the
way `source_type` does (below). When both `job_ids` (Ask's attachment scope) and `filters` are set
on the same `Query`, `HybridSearchService` **intersects** the two resolved vector-id sets
(`_intersect_optional`) rather than one overriding the other. The same "zero real results found ⇒
return `[]`, never fall back to the unconstrained index" rule `job_ids` scoping applies (previous
section) extends to `filters` too.

**`source_type` deliberately stays outside this mechanism.** It's the one `FILTER_REGISTRY` entry
with `resolves_pre_fusion=False` — `source_kind` lives on the *chunk*, not the file, so it isn't
resolvable via `MetadataDB` the way the others are. It keeps its own dedicated `Query.source_type`
field and the existing post-fusion `_filter_by_source_type` mechanism described above, completely
unchanged. It's listed in `FILTER_REGISTRY` purely so `GET /search/filters` (below) presents one
complete, self-describing view of everything Search can filter on — a `FilterClause` naming
`"source_type"` reaching `Query.filters` is a caller bug, and `Query.__post_init__` rejects it
immediately (a `ValueError` inside the same construction step every other bad filter already
fails at, so it surfaces as a clean 400, not a 500 raised deep inside `search()`).

**Discovery API — `GET /search/filters`.** Returns `FiltersOut{filters: list[FilterFieldOut]}`
built straight from `FILTER_REGISTRY` (`apps/api/routes/search.py` and its cloud twin;
`apps_shared/wire.py` for the shared response types), self-describing enough that the frontend's
filter panel — or, eventually, an LLM tool wrapper — can construct valid filter clauses from this
response alone, with no hardcoded knowledge of what fields exist. Mirrors the existing
`GET /ollama/recommendations` convention of a flat model wrapping a list of self-describing option
objects. No LLM tool-calling integration is wired up anywhere in this codebase yet
(`LLMCapabilities.supports_tools` is a dead, always-`False` placeholder) — this endpoint only
makes the API surface ready for one to be added later.

**Wire format — `GET /search?filters=...`.** A single JSON-encoded array of
`{"field", "operator", "value"}` objects, e.g.
`?filters=[{"field":"extension","operator":"in","value":["pdf"]}]` — not one query param per
filter type. `apps_shared/wire.py`'s `parse_filter_clauses` does the JSON parsing plus two pieces
of wire-to-domain coercion both desktop and cloud routes need identically: `datetime` fields
arrive as ISO-8601 strings (JSON has no date type) and are parsed to real `datetime` objects
before reaching SQL — passing a bare string through would compare a `timestamptz` column against
untyped text, which Postgres rejects — and `path_prefix` (`folder`) values are normalized via
`discoverer/domain/hashing.py`'s `normalize_folder_prefix` (shared with `indexing.py`'s folder
removal/document-count features, not re-derived), so a folder filter matches the same rows those
features do. `sourceType`/`Query.source_type` stays its own separate, unchanged query param.

Audio/video files have no extractor at all yet (`modules/shared/common.py`'s
`SUPPORTED_EXTENSIONS`) — the frontend filter shows that category disabled with an explanatory
tooltip rather than silently omitting it or pretending it works.

### Reciprocal Rank Fusion

`score = Σ weight / (k + rank)`, default `k = 60`.

Fusion is over **ranks, not raw scores**, because cosine similarity and BM25 scores are not on a
comparable scale and cannot be meaningfully added. Implemented in
[`retrieval/domain/fusion.py`](../omnifile/modules/retrieval/domain/fusion.py) because langchain's
`EnsembleRetriever` was removed in langchain 1.x and langchain-community is sunset.

### Orphaned vectors

A vector id with no chunk row is logged and **skipped** rather than raised. This happens when a
a vector outlives its chunk row — for example a superseded document version. An omitted result
is better than an uncitable one.

## Staleness: dense is live, sparse is not

`DenseRetriever` queries pgvector directly, so it is always current. `BM25Retriever` holds a
**materialised, in-memory copy** of the corpus and goes stale the moment new documents are indexed.

`ISearchService.refresh()` exists for exactly this, and **must be called after an ingestion run**:

```python
service.refresh()   # dense: no-op; sparse: rebuilds the BM25 corpus
```

`IRetriever.refresh()` is a non-abstract no-op by default, so retrievers that read live from their
store are correct without implementing anything — only BM25 overrides it. (Same pattern as
`IArtifactBuffer.save_many`.)

⚠️ Nothing calls `refresh()` automatically. The demo UI calls it after each indexing run. When the
API layer lands it will need its own refresh policy.

## Configuration

[`config/retrieval.py`](../omnifile/config/retrieval.py):

| Field | Default | Meaning |
|---|---|---|
| `default_top_k` / `max_top_k` | 10 / 100 | requested and hard-capped result count |
| `candidate_multiplier` | 4 | each retriever fetches `top_k × 4` so a document ranked well by one retriever and just outside the other's cut still gets fused |
| `rrf_k` | 60 | RRF smoothing constant; smaller amplifies rank differences |
| `dense_weight` / `sparse_weight` | 1.0 / 1.0 | per-retriever fusion weights |
| `search_mode` | `HYBRID` | which retriever(s) a query with no explicit `Query.strategy` uses -- see below |
| `use_reranker` | `False` (desktop overrides `True` at startup, see `apps/api/main.py`) | whether a `CrossEncoderReranker` runs after fusion |

## Settings: search mode and reranking

Desktop's Settings page (Advanced section) exposes two of the fields above --
"Search mode" (`search_mode`: Dense / Sparse (BM25) / Hybrid) and
"Reranking" (`use_reranker`, on/off) -- as user-facing, persisted settings.
Both apply to Search and Ask alike, because both read the *same*
`RetrievalConfig` instance:

- **`search_mode`** is a live in-place mutation, the same pattern
  `default_top_k` already used: `HybridSearchService` and `RagAnswerer`
  (Ask's RAG pipeline, see `modules/generation/application/rag_answerer.py`)
  are both handed the process's one `RetrievalConfig` by reference at
  startup, so `POST /settings` writing `retrieval.search_mode = ...` reaches
  the very next `GET /search` or Ask turn with no rebuild. `GET /search`'s
  own `strategy` query param still overrides it per-request when the caller
  sets one (the frontend never does today, so this setting is what actually
  decides Search's behavior in practice).
- **`use_reranker`** is not something either service re-reads per call --
  whether a reranker exists at all is fixed at `HybridSearchService`
  construction time (see `retrieval/application/factory.py::build_search_service`).
  Toggling it therefore rebuilds `search_service` (reusing the already-built
  embedder/vector_store/metadata_db, so only the BM25 index and, if turning
  reranking on, the cross-encoder model itself reload -- not a fresh
  embedding pass), then rebuilds `answer_service`/`chat_agent` the same way
  an LLM/VLM settings change already does.

Both are persisted to `app_settings` (`search_mode`/`reranking_enabled`
columns) and reloaded into a fresh `RetrievalConfig` at the next backend
start -- see `apps/api/main.py`'s `retrieval_config` construction, which
also fixed a pre-existing gap where `default_top_k` was written to
`app_settings` on every save but never actually read back into
`RetrievalConfig` at startup (silently reverting to `10` on every restart
until now).

Desktop-only for now: `apps/api_cloud/routes/settings.py` shares the wire
shape (`SettingsIn.searchMode`/`.rerankingEnabled`) but doesn't yet apply
either field to a tenant's own `RetrievalConfig` -- see
`SETTINGS_ARCHITECTURE.md`'s "If you're extending this page" for what
threading it through cloud's route body would need.

## Evaluating it

> **There are now two evaluation tools, both also reachable from the desktop
> app's Retrieval Evaluation page (test mode only).** BEIR — described below,
> and still the only way to compare against published baselines — and **Corpus
> Evaluation**, which measures retrieval on the user's *own* documents with
> generated queries and their own relevance judgments. See
> **`benchmarks/README.md`** for both (data layout, code map, invariants) and
> `docs/components/desktop_app.md` for the UI.

`scripts/eval_beir.py` is the **public-dataset** benchmark. It runs a real IR benchmark with
real relevance judgments, which is the only way to answer *"is our retrieval implementation
correct?"* rather than just *"which of my three strategies wins on examples I wrote myself?"*

**Indexing and scoring are separate steps** — a large index (tens of minutes) is built once and
scored many times, so re-scoring never re-indexes:

```bash
pip install -e ".[eval]"                                       # installs `datasets`
python scripts/eval_beir.py list                               # datasets + time estimates
python scripts/eval_beir.py index --dataset scifact --embed-workers 8   # build once
python scripts/eval_beir.py score --dataset scifact            # score (seconds, repeatable)
python scripts/eval_beir.py score --dataset nfcorpus,scifact,arguana    # mean across datasets
python scripts/eval_beir.py score --dataset scifact --queries 0         # full, definitive
python scripts/eval_beir.py run   --dataset scifact            # index then score in one go
```

Reports **nDCG@10** (BEIR's standard metric), Recall@k, MRR, latency, and (on `index`) **throughput
in docs/sec**. A multi-dataset `score` prints the mean nDCG@10 across datasets, which is how BEIR is
normally reported.

**Isolation & persistence** (why the split exists):

- Each dataset gets its **own PostgreSQL database** `omnifile_beir_<dataset>`, derived from
  `METADATA_DATABASE_URL` and **auto-created**. The benchmark never touches your test database, and
  the test suite never touches the benchmark.
- Vectors live in that database; the accompanying `manifest.json` persists under
  `data/beir/<dataset>/` (gitignored). `score`
  reads them **read-only**; `index` **refuses to overwrite** an existing index without `--force`, so
  a completed index can't be wiped by accident.
- The manifest records the filename→doc-id map, so `score` reconstructs which document each result
  refers to without re-indexing.

⚠️ **Id coercion.** BEIR datasets are inconsistent about id types — nfcorpus uses string ids, but
scifact's qrels load `query-id`/`corpus-id` as **ints** while the corpus keeps them as **strings**.
The loader coerces every id to `str`, or the join silently matches nothing and every metric comes
out `0.0000`.

### Datasets

Capped at ~8.7K documents on purpose:

| Dataset | ~Docs | Note |
|---|---|---|
| `nfcorpus` | 3.6K | medical, jargon-heavy — the sharpest test of whether BM25 adds anything |
| `scifact` | 5.2K | scientific claim verification; short claims |
| `arguana` | 8.7K | argument retrieval; unusually long queries |

Larger BEIR sets (scidocs ~26K, fiqa ~58K, trec-covid ~171K, and the million-document sets) are
omitted because **ingestion, not retrieval, is the bottleneck** — indexing them through this
pipeline takes hours to days. Any BEIR name still works via `--dataset`; it just has no size
estimate. Measured throughput is ~3.5 docs/sec, and the script warns before a long run.

Two things it gets deliberately right:

- **nDCG uses the trec_eval convention** — `DCG = Σ relᵢ / log₂(i+1)` with **linear** gain, not
  `2^rel − 1`. The other convention silently produces numbers that cannot be compared to published
  baselines.
- **Subsetting never drops relevant documents.** Every document judged relevant to a selected query
  is always indexed; the remaining budget is filled with distractors. Taking an arbitrary corpus
  slice would discard most relevant docs and make Recall meaningless. Judged documents that did not
  make it into the index are excluded from scoring rather than counted as misses.

The two subsetting flags belong to different steps and are **not** equivalent:

- **`--docs` (on `index`)** subsets the corpus → removes distractors → inflates every score →
  **breaks comparability** with published baselines. Use it only for a fast shake-out.
- **`--queries` (on `score`)** samples queries → an *unbiased* estimate of the full-set mean, just
  noisier. Use `--queries 0` for the definitive number.

**The most valuable use of this harness:** compare your *sparse* nDCG@10 (on a full `--queries 0`
run) against the published BM25 baseline for the same dataset. If it lands far below, that is a bug
in tokenization or BM25 parameters — not evidence about hybrid retrieval. Without that check you
cannot tell a weak implementation from a genuine finding.

## Known limitations

- **`get_all()` loads the entire corpus into memory** to build the BM25 index. Fine at current
  scale; the first thing to revisit as the index grows.
- **`refresh()` is manual** — see above.
- **No connection pooling.** `PostgresChunkStore._connect()` and `PostgresMetadataDB._connect()`
  open a new connection per call.
- **Superseded versions are not cleaned up.** A changed file gets a new `job_id`, and the old
  version's chunks and vectors remain — so search can return stale text. `get_vector_ids_by_job`
  is the prerequisite for fixing this; the cleanup itself is not built.
- **No API.** `apps/api/routes/search.py` is still a stub; retrieval is reachable through the
  demo UI and the factory only.

## Files

| File | Role |
|---|---|
| `config/retrieval.py` | `RetrievalConfig` |
| `modules/retrieval/application/factory.py` | composition root — `build_search_service` |
| `modules/retrieval/application/search_services.py` | `HybridSearchService` |
| `modules/retrieval/application/dense_retriever.py` | dense (pgvector) retrieval |
| `modules/retrieval/application/sparse_retriever.py` | BM25 retrieval |
| `modules/retrieval/domain/fusion.py` | RRF |
| `modules/retrieval/contracts/search_interface.py` | `IRetriever`, `ISearchService` |
| `modules/metadata_storage/contracts/chunk_store.py` | `ChunkStore` port |
| `modules/metadata_storage/infrastructure/postgres_chunks.py` | `PostgresChunkStore` |
| `modules/shared/schemas.py` | `Query`, `SearchStrategy`, `RetrievalCandidate`, `SearchResult`, `ChunkRecord` |
| `modules/shared/postgres_init.py` | `METADATA_TABLE`, `CHUNKS_TABLE` DDL |
| `scripts/eval_beir.py` | BEIR benchmark — the project's only RAG benchmark |
| `e2e/app.py` | throwaway Streamlit demo (`pip install -e ".[demo]"`) |
