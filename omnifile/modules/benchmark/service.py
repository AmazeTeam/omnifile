"""
BEIR retrieval-benchmark core, importable by both the CLI (scripts/eval_beir.py)
and the UI (e2e/views/benchmark.py).

Indexing and scoring are separate so an expensive index is built once and scored
many times. Each dataset is fully isolated in its own PostgreSQL database
(`omnifile_beir_<dataset>`, auto-created) -- buffers, metadata, chunks, and
pgvector embeddings all live there -- plus its own artifact dir under
`data/beir/<dataset>/` for the manifest. `score_dataset` is read-only;
`index_dataset` refuses to overwrite an existing index unless `force=True`.

No printing here -- callers render progress via `progress_cb` and results from the
returned dicts.
"""
from __future__ import annotations

import json
import math
import random
import re
import shutil
import statistics
import tempfile
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit, urlunsplit

import psycopg
from psycopg import sql

from omnifile.config.retrieval import RetrievalConfig
from omnifile.config.worker import WorkerConfig
from omnifile.modules.image_analysis.contracts.vision_client import IVisionClient
from omnifile.modules.retrieval.application.factory import build_search_service
from omnifile.modules.shared.schemas import Query, SearchStrategy
from omnifile.modules.text_indexing.application.factory import build_text_indexing_engine

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")
_DB_UNSAFE = re.compile(r"[^a-z0-9_]")

SECONDS_PER_DOC = 0.30  # rough, for the time estimate only
LONG_RUN_WARNING_MINUTES = 30
ARTIFACT_ROOT = Path("data/beir")
RESULTS_ROOT = Path("data/benchmark_results")
RUNS_LOG = RESULTS_ROOT / "runs.jsonl"

# Retrieval metrics tracked per (dataset, strategy) run -- see evaluate().
# Central list so the UI can render/plot/diff generically instead of
# hardcoding column names in three places; add a new metric to evaluate()'s
# return dict and here, nowhere else needs to change. `higher_is_better`
# drives which direction counts as "improved" when rendering an A/B delta
# (latency is the only metric here where lower is the win).
METRICS: dict[str, dict] = {
    "ndcg": {"label": "nDCG@k", "higher_is_better": True},
    "recall": {"label": "Recall@k", "higher_is_better": True},
    "precision": {"label": "Precision@k", "higher_is_better": True},
    "hit_rate": {"label": "Hit Rate@k", "higher_is_better": True},
    "mrr": {"label": "MRR", "higher_is_better": True},
    "p50": {"label": "p50 latency (ms)", "higher_is_better": False},
    "p95": {"label": "p95 latency (ms)", "higher_is_better": False},
}

# progress_cb(done: int, total: int, docs_per_sec: float)
ProgressCB = Callable[[int, int, float], None]

# phase_cb(phase: str) -- announces a long step that reports no numeric progress
# of its own. Both index and score spend most of their wall-clock time BEFORE
# their first countable unit (downloading the corpus from HuggingFace, building
# the BM25 corpus over every chunk), so without this a caller's progress bar sits
# at 0 for the entire visible run and then jumps to 100%. See PHASE_* below.
PhaseCB = Callable[[str], None]

PHASE_DOWNLOADING = "downloading"     # fetching/loading the BEIR dataset
PHASE_PREPARING = "preparing"         # materialising docs / resetting the DB
PHASE_INDEXING = "indexing"           # the countable indexing loop
PHASE_BUILDING_RETRIEVER = "building retriever"  # embedder + BM25 corpus build
PHASE_SCORING = "scoring"             # the countable query loop


class IndexExistsError(RuntimeError):
    """index_dataset called on an already-indexed dataset without force=True."""


class NotIndexedError(RuntimeError):
    """score_dataset called on a dataset that has not been indexed."""


@dataclass(frozen=True)
class DatasetInfo:
    docs: int
    note: str


DATASETS: dict[str, DatasetInfo] = {
    "nfcorpus": DatasetInfo(3_633, "medical, jargon-heavy -- the sharpest test of BM25"),
    "scifact": DatasetInfo(5_183, "scientific claim verification; short claims"),
    "arguana": DatasetInfo(8_674, "argument retrieval; unusually long queries"),
}


# ── ids, paths, database naming ───────────────────────────────────────────


def dataset_db_name(dataset: str) -> str:
    return "omnifile_beir_" + _DB_UNSAFE.sub("_", dataset.lower())


def _swap_db(url: str, dbname: str) -> str:
    return urlunsplit(urlsplit(url)._replace(path=f"/{dbname}"))


def ensure_dataset_db(base_url: str, dataset: str) -> str:
    """Return the dataset's own database URL, creating the database if missing."""
    name = dataset_db_name(dataset)
    dataset_url = _swap_db(base_url, name)
    maintenance_url = _swap_db(base_url, "postgres")
    with psycopg.connect(maintenance_url, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (name,)
        ).fetchone()
        if not exists:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    return dataset_url


def dataset_dir(dataset: str) -> Path:
    return ARTIFACT_ROOT / dataset


def manifest_path(dataset: str) -> Path:
    return dataset_dir(dataset) / "manifest.json"


def read_manifest(dataset: str) -> dict | None:
    path = manifest_path(dataset)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def is_indexed(dataset: str) -> bool:
    return manifest_path(dataset).exists()


def estimated_minutes(dataset: str, embed_workers: int = 1) -> float:
    info = DATASETS.get(dataset)
    docs = info.docs if info else 0
    return docs * SECONDS_PER_DOC / max(1, embed_workers) / 60


def list_datasets() -> list[dict]:
    """Known datasets with their indexed state (reads the manifest if present)."""
    rows = []
    for name, info in DATASETS.items():
        manifest = read_manifest(name)
        rows.append(
            {
                "name": name,
                "docs": info.docs,
                "note": info.note,
                "indexed": manifest is not None,
                "indexed_at": manifest.get("indexed_at") if manifest else None,
                "n_docs": manifest.get("n_docs") if manifest else None,
                "embedding_model": manifest.get("embedding_model") if manifest else None,
            }
        )
    return rows


# ── loading & subsetting ──────────────────────────────────────────────────


def load_beir(dataset: str):
    """Return (corpus, queries, qrels, split) with all ids coerced to str.

    BEIR is inconsistent about id types (scifact loads query-id/corpus-id as ints
    while the corpus keeps _id as a string); coercing every id to str makes the
    join dataset-agnostic -- otherwise it silently matches nothing and every
    metric comes out 0.
    """
    from datasets import load_dataset

    corpus_rows = load_dataset(f"BeIR/{dataset}", "corpus")["corpus"]
    query_rows = load_dataset(f"BeIR/{dataset}", "queries")["queries"]
    qrel_splits = load_dataset(f"BeIR/{dataset}-qrels")
    split = "test" if "test" in qrel_splits else list(qrel_splits.keys())[0]

    corpus = {
        str(row["_id"]): (row.get("title") or "", row.get("text") or "")
        for row in corpus_rows
    }
    queries = {str(row["_id"]): row["text"] for row in query_rows}

    qrels: dict[str, dict[str, int]] = {}
    for row in qrel_splits[split]:
        if int(row["score"]) > 0:
            qrels.setdefault(str(row["query-id"]), {})[str(row["corpus-id"])] = int(
                row["score"]
            )
    return corpus, queries, qrels, split


def select_docs(corpus, queries, qrels, n_docs: int, seed: int = 0) -> set[str]:
    """Which documents to index. Full corpus by default; a subset always keeps
    every relevant doc and pads with random distractors."""
    if not n_docs:
        return set(corpus.keys())
    rng = random.Random(seed)
    judged = [q for q in qrels if q in queries]
    relevant = {d for q in judged for d in qrels[q]} & corpus.keys()
    selected = set(relevant)
    distractors = [d for d in corpus if d not in selected]
    rng.shuffle(distractors)
    selected.update(distractors[: max(0, n_docs - len(selected))])
    return selected


def materialise(corpus, doc_ids: set[str], target: Path) -> dict[str, str]:
    """Write each document as a .txt file named after its id; return filename->doc."""
    target.mkdir(parents=True, exist_ok=True)
    filename_to_doc: dict[str, str] = {}
    for index, doc_id in enumerate(sorted(doc_ids)):
        safe = _UNSAFE.sub("_", doc_id)
        name = f"{safe}.txt"
        if name in filename_to_doc:
            name = f"{safe}__{index}.txt"
        title, text = corpus[doc_id]
        body = f"{title}\n\n{text}".strip() if title else text
        (target / name).write_text(body, encoding="utf-8")
        filename_to_doc[name] = doc_id
    return filename_to_doc


# ── scoring ───────────────────────────────────────────────────────────────


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round(pct / 100 * len(ordered) + 0.5) - 1))
    return ordered[index]


def evaluate(service, job_to_doc, queries, qrels, judged, strategy, top_k, scorable,
             on_query=None):
    ndcgs, recalls, rrs, precisions, hits, latencies_ms = [], [], [], [], [], []
    for qid in judged:
        # Tick once per query (including ones skipped below for having no
        # scorable relevant docs), so a progress counter reaches its total.
        if on_query is not None:
            on_query()
        relevant = {d: s for d, s in qrels[qid].items() if d in scorable}
        if not relevant:
            continue
        started = time.perf_counter()
        results = service.search(Query(text=queries[qid], top_k=top_k, strategy=strategy))
        latencies_ms.append((time.perf_counter() - started) * 1000)

        ranked_docs: list[str] = []
        for result in results:
            doc_id = job_to_doc.get(result.job_id)
            if doc_id and doc_id not in ranked_docs:
                ranked_docs.append(doc_id)

        dcg = sum(
            relevant.get(doc_id, 0) / math.log2(rank + 1)
            for rank, doc_id in enumerate(ranked_docs[:top_k], start=1)
        )
        ideal = sorted(relevant.values(), reverse=True)[:top_k]
        idcg = sum(s / math.log2(r + 1) for r, s in enumerate(ideal, start=1))
        ndcgs.append(dcg / idcg if idcg else 0.0)

        top = ranked_docs[:top_k]
        found = set(top) & relevant.keys()
        recalls.append(len(found) / len(relevant))
        # Precision@k: of the k results actually returned, how many were relevant
        # (distinct from recall, which is out of the *possible* relevant docs).
        precisions.append(len(found) / len(top) if top else 0.0)
        # Hit Rate / Success@k: did the query find ANYTHING relevant at all --
        # a blunter, more team-readable number than nDCG ("we found it 92% of
        # the time") that a partial/low-ranked hit can still satisfy.
        hits.append(1.0 if found else 0.0)
        first = next((i for i, d in enumerate(top, 1) if d in relevant), None)
        rrs.append(1 / first if first else 0.0)

    return {
        "ndcg": statistics.fmean(ndcgs) if ndcgs else 0.0,
        "recall": statistics.fmean(recalls) if recalls else 0.0,
        "precision": statistics.fmean(precisions) if precisions else 0.0,
        "hit_rate": statistics.fmean(hits) if hits else 0.0,
        "mrr": statistics.fmean(rrs) if rrs else 0.0,
        "p50": statistics.median(latencies_ms) if latencies_ms else 0.0,
        "p95": _percentile(latencies_ms, 95),
        "n": len(ndcgs),
    }


# ── index / score ─────────────────────────────────────────────────────────


class _NoVlmClient(IVisionClient):
    """Explicit "no VLM" stub injected into every BEIR index run.

    BEIR corpora are materialised as plain-text ``.txt`` files (see
    ``materialise``), which route to ``TextExtractor`` --
    ``TextExtractor.extract_images()`` always returns ``[]`` (the base
    ``Extractor`` default), so no image ever reaches ``queued_analyze_image``
    and the image-analysis stage is never functionally exercised.

    That was already true before this class existed; injecting this stub
    turns it from an implicit consequence of extractor behaviour into a
    structural guarantee: ``build_text_indexing_engine`` would otherwise
    default-construct a REAL ``OpenAICompatibleVisionClient`` (reading
    GROQ_API_KEYS, though never calling out). Passing this
    instead means BEIR indexing needs no VLM provider configured at all, and
    ``analyze()`` raises loudly rather than silently making a real (billed)
    VLM call if a future bug ever did queue an image.
    """

    def analyze(self, image_path):  # noqa: D102 - see class docstring
        raise RuntimeError(
            "BEIR indexing must never analyse images -- BEIR corpora are "
            f"text-only. Got an unexpected image-analysis request for "
            f"{image_path}; this indicates a bug (an image was queued)."
        )


def index_dataset(
    dataset: str,
    *,
    base_url: str,
    embedder,
    docs: int = 0,
    force: bool = False,
    extract_workers: int = 1,
    embed_workers: int = 1,
    store_workers: int = 1,
    progress_cb: ProgressCB | None = None,
    phase_cb: PhaseCB | None = None,
) -> dict:
    """Index a BEIR dataset into its own persistent PostgreSQL database; return the manifest.

    Reports progress via ``progress_cb(done, total, docs_per_sec)`` during the
    countable indexing loop, and ``phase_cb(phase)`` for the long steps before it
    (download, materialise) which have no per-unit progress of their own. Raises
    IndexExistsError if already indexed and ``force`` is False.
    """
    if is_indexed(dataset) and not force:
        raise IndexExistsError(f"{dataset} is already indexed; pass force=True to re-index.")

    if phase_cb:
        phase_cb(PHASE_DOWNLOADING)
    db_url = ensure_dataset_db(base_url, dataset)
    corpus, queries, qrels, split = load_beir(dataset)
    doc_ids = select_docs(corpus, queries, qrels, docs)
    total = len(doc_ids)

    if phase_cb:
        phase_cb(PHASE_PREPARING)
    ddir = dataset_dir(dataset)
    ddir.mkdir(parents=True, exist_ok=True)
    corpus_dir = Path(tempfile.mkdtemp(prefix=f"beir_{dataset}_corpus_"))
    filename_to_doc = materialise(corpus, doc_ids, corpus_dir)

    config = WorkerConfig(
        metadata_database_url=db_url,
        extract_workers=extract_workers,
        embed_workers=embed_workers,
        store_workers=store_workers,
    )

    # The manifest must record which model actually produced these vectors,
    # not WorkerConfig's default -- `embedder` is caller-supplied and may be a
    # different model than the product default, which is the whole point of
    # comparing runs across models.
    embedding_model_name = getattr(embedder, "model_name", None) or config.embedding_model_name
    dimension = len(embedder.embed([{"chunk_id": 0, "text": "probe"}], "probe")[0].vector)

    # Reset THIS dataset's own database COMPLETELY -- both the permanent tables
    # (metadata/chunks/vectors) and the transient buffer tables (jobs +
    # metadata_buffer/chunks_buffer/vector_buffer/extracted_images).
    #
    # Dropping the buffers is what fixes the "indexes 0 vectors" bug. A
    # per-dataset DB created by an OLDER build keeps its old buffer schema
    # forever, because buffer init uses CREATE TABLE IF NOT EXISTS -- which
    # never adds newly-introduced columns (e.g. chunks_buffer.image_index /
    # source_kind, added with the image feature) to an already-existing table.
    # Every chunk insert then fails with 'column "image_index" ... does not
    # exist', so no chunk is stored, nothing is embedded, and the run ends with
    # zero vectors. Dropping the buffers here lets the engine's store
    # constructors (below) recreate them fresh at the CURRENT schema. This also
    # subsumes the old "clear leftover jobs so progress isn't inflated" reset:
    # jobs is recreated empty. CASCADE makes the drop order-independent (the
    # buffer children FK to jobs).
    with psycopg.connect(db_url) as conn:
        for table in (
            "vectors", "chunks", "metadata",
            "chunks_buffer", "vector_buffer", "metadata_buffer", "extracted_images",
            "jobs",
        ):
            conn.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
        conn.commit()

    def _permanent_doc_count() -> int:
        with psycopg.connect(db_url) as conn:
            row = conn.execute("SELECT COUNT(DISTINCT job_id) FROM metadata").fetchone()
            return row[0] if row else 0

    # Building the engine constructs every store (PostgresMetadataDB, the
    # buffers, PgVectorStore, ...), and each store's schema init recreates its
    # table -- so all tables just dropped above come back at the current schema
    # before anything reads or writes them. vision_client is explicitly the
    # no-op stub above -- BEIR is text-only and must never touch a real VLM (see
    # _NoVlmClient's docstring).
    # Benchmark indexing is not real user work -- it must never be gated by
    # (or consume) the Omni balance. license_store=None would mean "use the
    # real default" (an actually-metered PostgresLicenseStore), same
    # None-means-default convention as metadata_db/chunk_store/vector_store,
    # so this needs an explicit no-op adapter instead, same as _NoVlmClient
    # just above for the same reason.
    from omnifile.modules.licensing.infrastructure.null_license_store import (
        NullLicenseStore,
    )

    engine = build_text_indexing_engine(
        config, embedder=embedder, vision_client=_NoVlmClient(),
        license_store=NullLicenseStore(),
    )

    before_docs = _permanent_doc_count()
    if phase_cb:
        phase_cb(PHASE_INDEXING)
    started = time.perf_counter()
    engine.start(corpus_dir, recursive=False)
    try:
        while True:
            status = engine.status()
            counts = status.get("counts", {})
            done = counts.get("done", 0) + counts.get("failed", 0)
            elapsed = time.perf_counter() - started
            if progress_cb:
                progress_cb(done, total, done / elapsed if elapsed else 0.0)
            if status.get("discovery_done") and not status.get("active"):
                break
            time.sleep(0.3)
    finally:
        engine.stop()

    elapsed = time.perf_counter() - started
    # Succeeded-document count comes from the PERMANENT metadata table (a delta,
    # immune to housekeeping pruning the transient jobs-status rows), not from
    # "enqueued" -- which also counts documents that failed during indexing.
    indexed = _permanent_doc_count() - before_docs
    if progress_cb:
        progress_cb(indexed, total, indexed / elapsed if elapsed else 0.0)

    manifest = {
        "dataset": dataset,
        "split": split,
        "embedding_model": embedding_model_name,
        "dimension": dimension,
        "db_name": dataset_db_name(dataset),
        "n_docs": indexed,
        "docs_per_sec": indexed / elapsed if elapsed else 0.0,
        "elapsed_seconds": elapsed,
        "indexed_at": datetime.now(timezone.utc).isoformat(),
        "filename_to_doc": filename_to_doc,
    }
    manifest_path(dataset).write_text(json.dumps(manifest), encoding="utf-8")
    shutil.rmtree(corpus_dir, ignore_errors=True)  # the .txt files aren't needed after indexing
    return manifest


def score_dataset(
    dataset: str,
    *,
    base_url: str,
    embedder,
    queries: int = 50,
    top_k: int = 10,
    use_reranker: bool = False,
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2",
    progress_cb: "Callable[[int, int], None] | None" = None,
    phase_cb: PhaseCB | None = None,
) -> dict:
    """Score a previously-built index (read-only). Raises NotIndexedError if absent.

    ``progress_cb(done, total)`` fires once per scored query across all three
    strategies (total == len(judged) * 3). ``phase_cb(phase)`` announces the two
    long setup steps that precede any countable work -- loading the BEIR dataset
    and building the retriever (whose BM25 index is built over every stored
    chunk). Those dominate wall-clock time on a small query sample, so without
    phase_cb a progress bar would sit at 0 for effectively the whole run.
    """
    manifest = read_manifest(dataset)
    if manifest is None:
        raise NotIndexedError(f"{dataset} is not indexed yet -- index it first.")
    filename_to_doc = manifest["filename_to_doc"]

    if phase_cb:
        phase_cb(PHASE_DOWNLOADING)
    db_url = _swap_db(base_url, manifest["db_name"])
    _, query_texts, qrels, _ = load_beir(dataset)

    if phase_cb:
        phase_cb(PHASE_BUILDING_RETRIEVER)
    config = WorkerConfig(
        metadata_database_url=db_url,
        embedding_model_name=manifest["embedding_model"],
    )
    retrieval_config = RetrievalConfig(use_reranker=use_reranker, reranker_model=reranker_model)
    service = build_search_service(config, retrieval_config, embedder=embedder)

    with psycopg.connect(db_url) as conn:
        job_to_doc = {
            job_id: filename_to_doc.get(Path(path).name)
            for job_id, path in conn.execute("SELECT job_id, path FROM metadata").fetchall()
        }
    indexed_docs = {d for d in job_to_doc.values() if d}

    judged = sorted(q for q in qrels if q in query_texts)
    if queries and queries < len(judged):
        judged = sorted(random.Random(0).sample(judged, queries))

    total = len(judged) * 3  # three strategies scored per query
    done = [0]

    def _tick() -> None:
        done[0] += 1
        if progress_cb is not None:
            progress_cb(done[0], total)

    if phase_cb:
        phase_cb(PHASE_SCORING)
    # Publish the total up front so the caller can render a real bar from the
    # first tick instead of briefly showing 0/0.
    if progress_cb is not None:
        progress_cb(0, total)

    reports = {}
    for strategy in (SearchStrategy.DENSE, SearchStrategy.SPARSE, SearchStrategy.HYBRID):
        reports[strategy.value] = evaluate(
            service, job_to_doc, query_texts, qrels, judged, strategy, top_k, indexed_docs,
            on_query=_tick,
        )

    return {
        "dataset": dataset,
        "reports": reports,
        "queries": len(judged),
        "docs": len(indexed_docs),
        "top_k": top_k,
        # Carried through from the manifest (not re-derived from `embedder`)
        # since the manifest is what actually dictates the stored vector
        # space -- this is the model/dimension the scores below are for,
        # which is what you need on hand to compare across runs later.
        "embedding_model": manifest["embedding_model"],
        "dimension": manifest.get("dimension"),
        "indexed_at": manifest.get("indexed_at"),
        "use_reranker": use_reranker,
        "reranker_model": reranker_model if use_reranker else None,
    }


# ── batch (index + score every dataset) ────────────────────────────────────


def batch_run(
    *,
    base_url: str,
    embedder,
    datasets: list[str] | None = None,
    docs: int = 0,
    queries: int = 50,
    top_k: int = 10,
    force: bool = False,
    use_reranker: bool = False,
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2",
    extract_workers: int = 1,
    embed_workers: int = 8,
    store_workers: int = 1,
    index_progress_cb: ProgressCB | None = None,
    score_progress_cb: "Callable[[int, int], None] | None" = None,
    phase_cb: PhaseCB | None = None,
    on_dataset_start: Callable[[str], None] | None = None,
    on_dataset_done: "Callable[[str, dict | None, str | None], None] | None" = None,
) -> dict:
    """Index (when needed or forced) then score every dataset, returning the
    combined ``{dataset: score_dataset(...)}`` results dict -- the exact shape
    the Score tab, ``results_to_json``/``results_to_csv``, and ``save_run`` all
    consume, so the batch reuses that whole path unchanged.

    Reuses ``index_dataset`` and ``score_dataset`` as-is (no duplicated
    indexing/scoring logic). A dataset already indexed is scored without
    re-indexing unless ``force`` is set. One dataset failing -- a download
    error, an indexing error, a missing index -- is reported through
    ``on_dataset_done`` (with the error string) and skipped, so the rest of the
    batch still completes.

    Callbacks (all optional, for UI progress):
        on_dataset_start(name)
        index_progress_cb(done, total, docs_per_sec)   -- forwarded to index_dataset
        score_progress_cb(done, total)                 -- forwarded to score_dataset
        phase_cb(phase)                                -- forwarded to both
        on_dataset_done(name, result_or_None, error_or_None)
    """
    names = datasets if datasets is not None else list(DATASETS.keys())
    results: dict = {}
    for name in names:
        if on_dataset_start:
            on_dataset_start(name)
        try:
            if force or not is_indexed(name):
                index_dataset(
                    name, base_url=base_url, embedder=embedder, docs=docs, force=force,
                    extract_workers=extract_workers, embed_workers=embed_workers,
                    store_workers=store_workers, progress_cb=index_progress_cb,
                    phase_cb=phase_cb,
                )
            result = score_dataset(
                name, base_url=base_url, embedder=embedder, queries=queries, top_k=top_k,
                use_reranker=use_reranker, reranker_model=reranker_model,
                progress_cb=score_progress_cb, phase_cb=phase_cb,
            )
            results[name] = result
            if on_dataset_done:
                on_dataset_done(name, result, None)
        except Exception as exc:  # noqa: BLE001 - one dataset must not sink the batch
            if on_dataset_done:
                on_dataset_done(name, None, f"{type(exc).__name__}: {exc}")
    return results


# ── export (JSON / CSV) ────────────────────────────────────────────────────
# Mirrors the human-judged benchmark's export options
# (omnifile.modules.benchmark.application.exporter): a Score/Batch results dict
# ({dataset_name: score_dataset(...)}) serialised for download or archiving.
# METRICS is the single source of truth for which columns appear, in what order,
# so JSON and CSV never drift from what the UI renders.


def results_to_json(results: dict) -> str:
    """Pretty JSON of a results dict, with a saved_at stamp (self-describing:
    each dataset already carries its embedding_model/dimension/indexed_at)."""
    return json.dumps(
        {"saved_at": datetime.now(timezone.utc).isoformat(), "results": results},
        indent=2,
    )


def results_to_csv(results: dict) -> str:
    """Tidy, spreadsheet-friendly CSV: one row per (dataset, strategy) with a
    column per metric (in METRICS order). Reused by the Score and Batch tabs."""
    import csv
    import io

    metric_keys = list(METRICS.keys())
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        ["dataset", "strategy", "top_k", "queries", "docs", "embedding_model", *metric_keys]
    )
    for name, result in results.items():
        for strategy, report in result.get("reports", {}).items():
            writer.writerow([
                name, strategy,
                result.get("top_k"), result.get("queries"), result.get("docs"),
                result.get("embedding_model") or "",
                *[round(report.get(key, 0.0), 4) for key in metric_keys],
            ])
    return buffer.getvalue()


# ── results persistence ────────────────────────────────────────────────────


def save_results(results: dict) -> Path:
    """Persist a Score-tab results dict ({dataset_name: score_dataset(...)}) to
    disk under RESULTS_ROOT; returns the file path written.

    Separate from the UI's browser download button: this leaves a permanent,
    timestamped local record so past runs -- across different embedding
    models -- can be compared later without depending on whatever the browser
    did with a downloaded file. Each dataset's report already carries its own
    ``embedding_model``/``dimension``/``indexed_at`` (see score_dataset), so
    the saved JSON is self-describing even if the file is moved or renamed;
    the model name is also folded into the filename for a quick eyeball scan
    of a results/ directory.
    """
    RESULTS_ROOT.mkdir(parents=True, exist_ok=True)
    names = "-".join(_UNSAFE.sub("_", name) for name in sorted(results))
    models = sorted({_UNSAFE.sub("_", r.get("embedding_model") or "unknown") for r in results.values()})
    model_tag = "+".join(models)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = RESULTS_ROOT / f"{timestamp}_{names}_{model_tag}.json"
    payload = {"saved_at": datetime.now(timezone.utc).isoformat(), "results": results}
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


# ── run history (A/B tracking across features) ─────────────────────────────


def save_run(
    label: str,
    dataset: str,
    reports: dict,
    *,
    embedding_model: str | None = None,
    dimension: int | None = None,
    top_k: int | None = None,
    queries: int | None = None,
    docs: int | None = None,
    notes: str = "",
    config: dict | None = None,
) -> dict:
    """Append one labeled, comparable run to the persistent history log
    (RUNS_LOG, JSON Lines -- one record per line, append-only, never rewritten
    except by delete_run).

    This is the A/B tracking mechanism: every time a RAG feature changes (a
    reranker gets added, a different embedding model, a new chunking
    strategy, ...), score the same dataset again, give the run a label
    describing what's different ("baseline", "+reranker"), and save it here.
    The Compare tab reads this log to plot the trend across every saved run
    and diff any two of them -- no spreadsheet, no re-running old
    configurations to remember what they scored.

    `reports` is score_dataset()'s ``reports`` dict ({strategy: metrics}).
    `config` is any additional freeform info worth recording about what
    produced this run, e.g. {"reranker": "ms-marco-MiniLM-L-6-v2"} -- kept
    schema-free deliberately, since which knobs matter changes as features
    get added; nothing here needs to change to record a new one.
    """
    record = {
        "run_id": str(uuid.uuid4()),
        "label": label,
        "notes": notes,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "dataset": dataset,
        "reports": reports,
        "embedding_model": embedding_model,
        "dimension": dimension,
        "top_k": top_k,
        "queries": queries,
        "docs": docs,
        "config": config or {},
    }
    RESULTS_ROOT.mkdir(parents=True, exist_ok=True)
    with RUNS_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
    return record


def load_runs(dataset: str | None = None) -> list[dict]:
    """Load the full saved run history, oldest first, optionally filtered to
    one dataset. A corrupt/partial line (e.g. a crash mid-write) is skipped
    rather than failing the whole load."""
    if not RUNS_LOG.exists():
        return []
    runs = []
    with RUNS_LOG.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                runs.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    if dataset:
        runs = [r for r in runs if r.get("dataset") == dataset]
    return runs


def delete_run(run_id: str) -> bool:
    """Remove one run from the history log by id. Returns True if it existed."""
    runs = load_runs()
    remaining = [r for r in runs if r.get("run_id") != run_id]
    if len(remaining) == len(runs):
        return False
    with RUNS_LOG.open("w", encoding="utf-8") as f:
        for r in remaining:
            f.write(json.dumps(r) + "\n")
    return True


def compare_runs(run_a: dict, run_b: dict, strategy: str) -> list[dict]:
    """Per-metric delta table between two runs' SAME strategy (dense/sparse/
    hybrid). Returns rows in METRICS' fixed order, each
    {metric, label, a, b, delta, delta_pct, improved}, ready for the UI to
    render directly -- ``improved`` already accounts for metrics where lower
    is better (latency).
    """
    a = (run_a.get("reports") or {}).get(strategy, {})
    b = (run_b.get("reports") or {}).get(strategy, {})
    rows = []
    for key, meta in METRICS.items():
        va, vb = a.get(key), b.get(key)
        if va is None or vb is None:
            continue
        delta = vb - va
        delta_pct = (delta / va * 100) if va else (100.0 if vb else 0.0)
        improved = (delta > 0) if meta["higher_is_better"] else (delta < 0)
        rows.append({
            "metric": key,
            "label": meta["label"],
            "a": va,
            "b": vb,
            "delta": delta,
            "delta_pct": delta_pct,
            "improved": improved,
        })
    return rows
