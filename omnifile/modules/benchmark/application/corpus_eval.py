"""Corpus evaluation: measure retrieval quality on the USER's own documents.

Where the BEIR side (service.py) scores public datasets with published qrels,
this scores a corpus the user picks, against relevance judgments the user
makes. It reuses the existing evaluation engine wholesale -- the same
entities, metrics, JSONL stores, EvaluationService and exporter -- and adds
only what a user-supplied corpus needs:

    1. An isolated index. The selected files are indexed into their own
       database (``omnifile_eval_<project>``), exactly the way BEIR isolates
       each dataset. Retrieval must be scoped to the corpus being evaluated
       or the metrics mean nothing; the production index is also left
       untouched (search never writes to it, but the corpus must be
       controlled).

    2. Generated queries, grounded in a source chunk. Each query is written
       by the LLM FROM a specific chunk, and that chunk id is kept on the
       query. It is the one piece of near-certain ground truth available
       without a human, so it is pre-seeded as a ``generated`` judgment --
       turning the evaluator's job from "label everything" into "confirm or
       correct", and giving a baseline score before any manual work.

A "project" is just a dataset id in the existing stores, so queries,
judgments, runs and metrics all live in the same JSONL layout under
``benchmarks/`` and every existing store works unchanged.
"""
from __future__ import annotations

import json
import logging
import random
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Callable
from urllib.parse import urlsplit, urlunsplit

from omnifile.modules.benchmark.domain.entities import (
    BenchmarkQuery,
    JudgmentSource,
    Label,
    QueryCategory,
)

if TYPE_CHECKING:
    from omnifile.config.benchmark import BenchmarkConfig
    from omnifile.config.worker import WorkerConfig

logger = logging.getLogger(__name__)

_DB_UNSAFE = re.compile(r"[^a-z0-9_]")

# Strategies scored from a single labelling pass. Judgments are per
# (query, chunk) and therefore strategy-independent, so this costs nothing
# beyond the retrieval itself.
STRATEGIES = ("dense", "sparse", "hybrid")

# Minimum chunk length to write a question from, per modality (see
# _sample_chunks). Prose below ~200 chars is usually a heading or page number;
# an image's caption+OCR is legitimately shorter, so it gets its own floor.
MIN_TEXT_CHUNK_CHARS = 200
MIN_IMAGE_CHUNK_CHARS = 80

# Extensions whose document IS an image (a standalone image file), as opposed
# to an image embedded inside a document.
_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "gif", "bmp", "webp", "tiff"}

# Auto Judge cost controls. The prompt is deliberately terse and the passage
# truncated: input tokens dominate the bill, and relevance is decidable from the
# opening of a chunk. Concurrency (not batching) is the throughput lever the
# OpenAI-compatible chat API actually offers -- it has no multi-prompt request.
AUTO_JUDGE_MAX_CHARS = 700
# Modest concurrency on purpose: hosted free tiers cap requests per minute
# (Groq's is 30 RPM), and a wider pool just converts the whole run into 429s.
# Measured: 6 workers failed 192 of 475 calls purely to rate limiting.
AUTO_JUDGE_CONCURRENCY = 3
# A transient failure (429, 5xx) is retried with linear backoff -- the same
# policy the VLM client uses. An UNUSABLE but successful reply is retried only
# once: if the model won't emit one of three words twice, waiting won't help.
AUTO_JUDGE_MAX_ATTEMPTS = 4
AUTO_JUDGE_BACKOFF_S = 3.0

PHASE_AUTO_JUDGING = "auto-judging"
PHASE_INDEXING = "indexing corpus"
PHASE_GENERATING = "generating queries"
PHASE_RETRIEVING = "retrieving"


def project_db_name(project_id: str) -> str:
    """Isolated database for one evaluation project."""
    return "omnifile_eval_" + _DB_UNSAFE.sub("_", project_id.lower())


def _swap_db(url: str, dbname: str) -> str:
    return urlunsplit(urlsplit(url)._replace(path=f"/{dbname}"))


def ensure_project_db(base_url: str, project_id: str) -> str:
    """Return the project's own database URL, creating the database if absent."""
    import psycopg
    from psycopg import sql

    name = project_db_name(project_id)
    with psycopg.connect(_swap_db(base_url, "postgres"), autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (name,)
        ).fetchone()
        if not exists:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    return _swap_db(base_url, name)


def drop_project_db(base_url: str, project_id: str) -> None:
    """Delete the project's isolated database (used when deleting a project)."""
    import psycopg
    from psycopg import sql

    name = project_db_name(project_id)
    with psycopg.connect(_swap_db(base_url, "postgres"), autocommit=True) as conn:
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
        )


_SYSTEM_PROMPT = (
    "You write realistic search queries for testing a document retrieval system.\n"
    "Given one excerpt from a document, write ONE question a real user might type "
    "into a search box that this excerpt would answer.\n"
    "Rules:\n"
    "- Ask about the CONTENT, in the user's own words. Do not copy distinctive "
    "phrases verbatim from the excerpt -- a query that quotes the text is trivially "
    "matchable and tells you nothing about retrieval quality.\n"
    "- Make it specific enough to have a right answer, not a generic topic word.\n"
    "- Do not mention 'the excerpt', 'the document', or 'this text'.\n"
    "- Return ONLY the question, one line, no numbering or quotes."
)

# Image chunks are a VLM's description + transcription of a figure, not prose
# the author wrote. A user looking for that figure asks for the *thing*
# ("the diagram showing X"), so the query should read that way rather than
# quoting the machine-written caption back.
_IMAGE_SYSTEM_PROMPT = (
    "You write realistic search queries for testing a document retrieval system.\n"
    "You will be given a machine-generated description of an IMAGE (a figure, "
    "chart, diagram, screenshot or photo) taken from a document, possibly with "
    "text transcribed from it.\n"
    "Write ONE question a real user might type to FIND that image.\n"
    "Rules:\n"
    "- Ask for the visual thing itself where it reads naturally -- e.g. 'which "
    "diagram shows...', 'where is the chart of...' -- or for the content it "
    "conveys.\n"
    "- Use the user's own words. Do not quote the description verbatim.\n"
    "- Do not mention 'the image description', 'the caption', or 'this text'.\n"
    "- Return ONLY the question, one line, no numbering or quotes."
)


class CorpusEvalService:
    """Builds, generates for, runs, and scores a user-corpus evaluation project.

    Collaborators are injected by the factory: the existing dataset/judgment/run
    stores, the EvaluationService (metrics), and an LLM client for generation.
    """

    def __init__(
        self,
        config: "BenchmarkConfig",
        worker_config: "WorkerConfig",
        dataset_store,
        judgment_store,
        run_store,
        evaluation,
        exporter,
        embedder=None,
        llm_client=None,
        judge_llm_client=None,
    ) -> None:
        self._config = config
        self._worker_config = worker_config
        self._datasets = dataset_store
        self._judgments = judgment_store
        self._runs = run_store
        self._evaluation = evaluation
        self._exporter = exporter
        self._embedder = embedder
        self._llm = llm_client
        # A separate client tuned for Auto Judge: temperature 0 and a tiny
        # max_tokens (see the composition root). Kept distinct from the
        # generation client, whose settings are the user's to change.
        self._judge_llm = judge_llm_client

    # ── projects ──────────────────────────────────────────────────────────
    def _project_dir(self, project_id: str) -> Path:
        return self._config.datasets_dir / project_id

    def _meta_path(self, project_id: str) -> Path:
        return self._project_dir(project_id) / "dataset.json"

    def list_projects(self) -> list[dict]:
        out: list[dict] = []
        for meta in self._datasets.list_datasets():
            if meta.get("kind") == "corpus_eval":
                out.append(self._decorate(meta))
        return out

    def get_project(self, project_id: str) -> dict | None:
        meta = self._datasets.load_dataset(project_id)
        if not meta or meta.get("kind") != "corpus_eval":
            return None
        return self._decorate(meta)

    def _decorate(self, meta: dict) -> dict:
        """Attach live counts so the UI can show progress without extra calls."""
        project_id = meta["id"]
        queries = self._datasets.load_queries(project_id)
        judgments = self._judgments.get_for_dataset(project_id)
        by_strategy = self._runs.latest_results_by_strategy(project_id)
        meta = dict(meta)
        meta["numQueries"] = len(queries)
        meta["numJudgments"] = len(judgments)
        meta["numHumanJudgments"] = sum(
            1 for j in judgments if j.source is JudgmentSource.HUMAN
        )
        meta["strategiesRun"] = sorted(by_strategy.keys())
        meta["dbName"] = project_db_name(project_id)
        return meta

    def create_project(self, name: str, paths: list[str]) -> dict:
        project_id = f"eval_{uuid.uuid4().hex[:10]}"
        directory = self._project_dir(project_id)
        directory.mkdir(parents=True, exist_ok=True)
        meta = {
            "id": project_id,
            "kind": "corpus_eval",
            "name": name.strip() or project_id,
            "paths": list(paths),
            "dbName": project_db_name(project_id),
            "status": "created",
            "createdAt": datetime.now(timezone.utc).isoformat(),
        }
        self._meta_path(project_id).write_text(json.dumps(meta, indent=2), encoding="utf-8")
        # queries.jsonl must exist for the dataset store to list the project.
        (directory / "queries.jsonl").touch()
        logger.info("Created corpus-eval project %s (%s)", project_id, name)
        return self._decorate(meta)

    def _update_meta(self, project_id: str, **fields) -> dict:
        meta = self._datasets.load_dataset(project_id)
        meta.update(fields)
        self._meta_path(project_id).write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return meta

    def delete_project(self, project_id: str) -> None:
        import shutil

        try:
            drop_project_db(self._worker_config.metadata_database_url, project_id)
        except Exception:  # noqa: BLE001 - a missing DB must not block cleanup
            logger.warning("Could not drop database for %s", project_id, exc_info=True)
        shutil.rmtree(self._project_dir(project_id), ignore_errors=True)
        for path in (
            self._config.judgments_dir / f"{project_id}.jsonl",
            self._config.runs_dir / project_id,
        ):
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            elif path.exists():
                path.unlink()

    # ── 1. build the isolated corpus index ────────────────────────────────
    def build_corpus(
        self,
        project_id: str,
        progress_cb: "Callable[[int, int, float], None] | None" = None,
        phase_cb: "Callable[[str], None] | None" = None,
    ) -> dict:
        """Index the project's selected paths into its OWN database.

        Reuses the product indexing engine unchanged, pointed at the project
        database -- the same isolation approach BEIR uses per dataset.
        """
        import time

        from omnifile.config.worker import WorkerConfig
        from omnifile.modules.text_indexing.application.factory import (
            build_text_indexing_engine,
        )

        meta = self._datasets.load_dataset(project_id)
        paths = [Path(p) for p in meta.get("paths", [])]
        if not paths:
            raise ValueError("This project has no files or folders selected.")

        db_url = ensure_project_db(self._worker_config.metadata_database_url, project_id)
        if phase_cb:
            phase_cb(PHASE_INDEXING)

        config = WorkerConfig(
            metadata_database_url=db_url,
            extract_workers=2,
            embed_workers=8,
            store_workers=1,
        )
        # Corpus-eval indexing is not real user work -- never gated by the
        # Omni balance, same reasoning as modules/benchmark/service.py (an
        # explicit no-op adapter, since license_store=None means "use the
        # real default" instead).
        from omnifile.modules.licensing.infrastructure.null_license_store import (
            NullLicenseStore,
        )

        engine = build_text_indexing_engine(
            config, embedder=self._embedder, license_store=NullLicenseStore()
        )

        started = time.perf_counter()
        indexed = 0
        for path in paths:
            if not path.exists():
                logger.warning("Skipping missing path %s", path)
                continue
            engine.start(path, recursive=path.is_dir())
            while True:
                status = engine.status()
                counts = status.get("counts", {})
                done = counts.get("done", 0) + counts.get("failed", 0)
                elapsed = time.perf_counter() - started
                if progress_cb:
                    progress_cb(done, max(done, status.get("enqueued", 0)),
                                done / elapsed if elapsed else 0.0)
                if status.get("discovery_done") and not status.get("active"):
                    break
                time.sleep(0.3)
            engine.stop()
            indexed = engine.status().get("counts", {}).get("done", 0)

        meta = self._update_meta(
            project_id,
            status="indexed",
            indexedAt=datetime.now(timezone.utc).isoformat(),
            documentCount=indexed,
        )
        logger.info("Corpus built for %s: %d document(s)", project_id, indexed)
        return self._decorate(meta)

    # ── 2. generate queries grounded in real chunks ───────────────────────
    def _sample_chunks(self, project_id: str, count: int) -> list[dict]:
        """Pick chunks to write questions from, spread across documents.

        Round-robin over documents rather than a flat random sample, so a
        single large file cannot dominate the query set.

        The minimum length is per-modality on purpose. An image chunk is a VLM
        caption plus whatever text was transcribed, so it is legitimately much
        shorter than a prose chunk -- measured on a real corpus, a flat 200-char
        floor kept 78% of text chunks but only 48% of image chunks, quietly
        biasing the query set away from images. The image floor is instead set
        just high enough to exclude "a logo"-grade captions.
        """
        import psycopg
        from psycopg.rows import dict_row

        db_url = _swap_db(self._worker_config.metadata_database_url, project_db_name(project_id))
        with psycopg.connect(db_url, row_factory=dict_row) as conn:
            rows = conn.execute(
                "SELECT c.vector_id, c.job_id, c.text, c.page_number, c.source_kind, "
                "       c.image_index, m.path "
                "FROM chunks c LEFT JOIN metadata m ON m.job_id = c.job_id "
                "WHERE length(c.text) >= CASE WHEN c.source_kind = 'image' THEN %s ELSE %s END",
                (MIN_IMAGE_CHUNK_CHARS, MIN_TEXT_CHUNK_CHARS),
            ).fetchall()

        if not rows:
            return []

        by_doc: dict[str, list[dict]] = {}
        for row in rows:
            by_doc.setdefault(row["job_id"], []).append(row)

        rng = random.Random(0)
        for chunks in by_doc.values():
            rng.shuffle(chunks)

        picked: list[dict] = []
        docs = sorted(by_doc)
        rng.shuffle(docs)
        index = 0
        while len(picked) < count:
            available = [d for d in docs if len(by_doc[d]) > index]
            if not available:
                break
            for doc in available:
                if len(picked) >= count:
                    break
                picked.append(by_doc[doc][index])
            index += 1
        return picked

    def generate_queries(
        self,
        project_id: str,
        count: int,
        progress_cb: "Callable[[int, int], None] | None" = None,
        phase_cb: "Callable[[str], None] | None" = None,
    ) -> list[BenchmarkQuery]:
        """Write ``count`` queries from sampled chunks and pre-seed judgments.

        Appends to any queries already saved, so a project's query set can be
        grown. Each generated query keeps the chunk it came from, and that
        chunk is recorded as a ``generated`` judgment (see module docstring).
        """
        from omnifile.modules.shared.schemas import Message, Role, TextContent

        if self._llm is None:
            raise RuntimeError(
                "No LLM configured -- set GROQ_API_KEYS to generate queries."
            )

        if phase_cb:
            phase_cb(PHASE_GENERATING)

        chunks = self._sample_chunks(project_id, count)
        if not chunks:
            raise ValueError(
                "No indexed text found for this project. Build the corpus first."
            )

        existing = self._datasets.load_queries(project_id)
        generated: list[BenchmarkQuery] = []

        for position, chunk in enumerate(chunks, start=1):
            excerpt = (chunk["text"] or "")[:1200]
            is_image = chunk.get("source_kind") == "image"
            prompt = _IMAGE_SYSTEM_PROMPT if is_image else _SYSTEM_PROMPT
            try:
                answer = self._llm.generate([
                    Message(role=Role.SYSTEM, content=[TextContent(text=prompt)]),
                    Message(role=Role.USER, content=[TextContent(text=excerpt)]),
                ])
                text = _clean_query(answer.text or "")
            except Exception:  # noqa: BLE001 - one bad generation must not sink the batch
                logger.warning("Query generation failed for a chunk; skipping.", exc_info=True)
                text = ""
            if not text:
                continue

            query = BenchmarkQuery(
                id=f"q{len(existing) + len(generated) + 1:04d}",
                query=text,
                category=QueryCategory.IMAGE if is_image else QueryCategory.TEXT,
                tags=["generated", "image" if is_image else "text"],
                source_vector_id=int(chunk["vector_id"]),
                source_path=chunk.get("path"),
                source_excerpt=excerpt[:400],
            )
            generated.append(query)
            if progress_cb:
                progress_cb(position, len(chunks))

        self._save_queries(project_id, existing + generated)

        # Pre-seed each generated query's own source chunk as relevant.
        for query in generated:
            if query.source_vector_id is None:
                continue
            self._evaluation.judge(
                project_id,
                query.id,
                query.source_vector_id,
                Label.RELEVANT.value,
                source=JudgmentSource.GENERATED,
            )

        self._update_meta(project_id, status="ready")
        logger.info("Generated %d queries for %s", len(generated), project_id)
        return generated

    # ── 3. retrieve over the isolated index, every strategy ───────────────
    def _search_service(self, project_id: str):
        """A search service bound to THIS project's index, not the product one."""
        from omnifile.config.retrieval import RetrievalConfig
        from omnifile.config.worker import WorkerConfig
        from omnifile.modules.retrieval.application.factory import build_search_service

        db_url = _swap_db(self._worker_config.metadata_database_url, project_db_name(project_id))
        config = WorkerConfig(
            metadata_database_url=db_url,
            embedding_model_name=self._worker_config.embedding_model_name,
        )
        return build_search_service(config, RetrievalConfig(), embedder=self._embedder)

    def run_retrieval(
        self,
        project_id: str,
        top_k: int = 10,
        strategies: "tuple[str, ...]" = STRATEGIES,
        progress_cb: "Callable[[int, int], None] | None" = None,
        phase_cb: "Callable[[str], None] | None" = None,
    ) -> dict:
        """Retrieve for every query under every strategy, capturing the results.

        All strategies are run in one pass because the judgments that score
        them are shared -- labelling the union of results once yields dense,
        sparse AND hybrid numbers.
        """
        from omnifile.modules.benchmark.domain.entities import RetrievedItem, RunResult
        from omnifile.modules.shared.schemas import Query, SearchStrategy

        if phase_cb:
            phase_cb(PHASE_RETRIEVING)

        queries = self._datasets.load_queries(project_id)
        if not queries:
            raise ValueError("This project has no queries yet.")

        service = self._search_service(project_id)
        paths = self._paths_by_job(project_id)

        total = len(queries) * len(strategies)
        done = 0
        for strategy in strategies:
            for query in queries:
                results = service.search(
                    Query(text=query.query, top_k=top_k, strategy=SearchStrategy(strategy))
                )
                run = RunResult(
                    query_id=query.id,
                    strategy=strategy,
                    top_k=top_k,
                    ran_at=datetime.now(timezone.utc).isoformat(),
                    results=[
                        RetrievedItem(
                            rank=r.rank,
                            vector_id=r.vector_id,
                            job_id=r.job_id,
                            score=r.score,
                            text=r.text,
                            source_kind=r.source_kind,
                            image_index=r.image_index,
                            page_number=r.page_number,
                            section_title=r.section_title,
                            path=paths.get(r.job_id),
                            sources=r.sources,
                        )
                        for r in results
                    ],
                )
                self._runs.record_results(
                    project_id, run, {"strategy": strategy, "top_k": top_k}
                )
                done += 1
                if progress_cb:
                    progress_cb(done, total)

        self._update_meta(project_id, status="retrieved", lastRunAt=datetime.now(timezone.utc).isoformat())
        return self.metrics(project_id)

    def _paths_by_job(self, project_id: str) -> dict[str, str]:
        import psycopg

        db_url = _swap_db(self._worker_config.metadata_database_url, project_db_name(project_id))
        with psycopg.connect(db_url) as conn:
            return {
                job_id: path
                for job_id, path in conn.execute("SELECT job_id, path FROM metadata").fetchall()
            }

    def _image_paths(self, project_id: str) -> dict[tuple[str, int], str]:
        """(job_id, image_index) -> a viewable file for that image.

        An image result is judged on whether the PICTURE answers the query, so
        the UI has to show it -- its VLM caption alone is the thing under test,
        not evidence. Embedded images live in the extraction scratch dir; a
        standalone image file is its own document, so its metadata path is used.
        """
        import psycopg

        db_url = _swap_db(self._worker_config.metadata_database_url, project_db_name(project_id))
        out: dict[tuple[str, int], str] = {}
        with psycopg.connect(db_url) as conn:
            try:
                for job_id, image_index, image_path in conn.execute(
                    "SELECT job_id, image_index, image_path FROM extracted_images"
                ).fetchall():
                    if image_path:
                        # Scratch paths are stored relative to the backend's
                        # working directory; the UI resolves them against the
                        # filesystem, so they must be absolute to load at all.
                        out[(job_id, int(image_index or 0))] = str(
                            Path(image_path).resolve()
                        )
            except Exception:  # noqa: BLE001 - table absent on a text-only corpus
                pass
            for job_id, path, extension in conn.execute(
                "SELECT job_id, path, extension FROM metadata"
            ).fetchall():
                if path and (extension or "").lower() in _IMAGE_EXTENSIONS:
                    out.setdefault((job_id, 0), str(Path(path).resolve()))
        return out

    # ── 4. judging + metrics ──────────────────────────────────────────────
    def judging_queue(self, project_id: str, strategy: str | None = None) -> list[dict]:
        """Every retrieved result across strategies, deduplicated per query,
        with any existing label attached.

        Deduplicating by (query, chunk) is the point of running strategies
        together: a chunk surfaced by both dense and hybrid is judged once.
        """
        by_strategy = self._runs.latest_results_by_strategy(project_id)
        queries = {q.id: q for q in self._datasets.load_queries(project_id)}
        judgments = {
            (j.query_id, j.vector_id): j for j in self._judgments.get_for_dataset(project_id)
        }

        images = self._image_paths(project_id)

        merged: dict[str, dict[int, dict]] = {}
        for strat, runs in by_strategy.items():
            if strategy and strat != strategy:
                continue
            for query_id, run in runs.items():
                bucket = merged.setdefault(query_id, {})
                for item in run.results:
                    entry = bucket.setdefault(
                        item.vector_id,
                        {
                            **item.to_dict(),
                            # vector_id is a 63-bit blake2b id -- far beyond
                            # JavaScript's 2^53 safe-integer range. Sent as a
                            # NUMBER it is silently rounded by the browser, and
                            # the id posted back never matches the real chunk,
                            # so judgments were written against a phantom id and
                            # never appeared. Serialise as a string; the API
                            # converts back to int on the way in.
                            "vector_id": str(item.vector_id),
                            "strategies": [],
                            "best_rank": item.rank,
                            # Present only for image results; the UI renders it
                            # so an image is judged on the picture, not its caption.
                            "image_path": (
                                images.get((item.job_id, item.image_index))
                                if item.source_kind == "image"
                                else None
                            ),
                        },
                    )
                    entry["strategies"].append(strat)
                    entry["best_rank"] = min(entry["best_rank"], item.rank)

        out: list[dict] = []
        for query_id, items in merged.items():
            query = queries.get(query_id)
            if query is None:
                continue
            ordered = sorted(items.values(), key=lambda e: e["best_rank"])
            for entry in ordered:
                judgment = judgments.get((query_id, int(entry["vector_id"])))
                entry["label"] = judgment.label.value if judgment else None
                entry["labelSource"] = judgment.source.value if judgment else None
            out.append(
                {
                    "query": query.to_dict(),
                    "results": ordered,
                    "judged": sum(1 for e in ordered if e["label"] is not None),
                    "total": len(ordered),
                }
            )
        out.sort(key=lambda q: q["query"]["id"])
        return out

    def judge(self, project_id: str, query_id: str, vector_id: int, label: str):
        """A human judgment. Always overwrites any suggestion for that pair --
        the store is latest-write-wins and this is written after Auto Judge."""
        return self._evaluation.judge(project_id, query_id, vector_id, label)

    # ── Auto Judge (LLM suggestions) ──────────────────────────────────────
    def auto_judge(
        self,
        project_id: str,
        overwrite_existing: bool = False,
        progress_cb: "Callable[[int, int], None] | None" = None,
        phase_cb: "Callable[[str], None] | None" = None,
        should_cancel: "Callable[[], bool] | None" = None,
    ) -> dict:
        """Label every unjudged retrieved result with an LLM, as suggestions.

        Cost is the whole design here: one call per (query, result) with a
        ~40-token instruction, the query, and the chunk text truncated to
        ``AUTO_JUDGE_MAX_CHARS``; temperature 0 and ``max_tokens`` just wide
        enough for the longest label. Nothing is asked for but the label, so
        there are no reasoning tokens to pay for. Calls run concurrently
        because the provider's chat API has no multi-prompt batching -- this is
        the throughput win actually available.

        Results already judged by a HUMAN are never touched. Existing
        suggestions are skipped unless ``overwrite_existing``.

        A response that is not exactly one of the three labels is retried once,
        then recorded as a failure and left unjudged rather than guessed at.
        """
        from concurrent.futures import ThreadPoolExecutor

        if self._judge_llm is None:
            raise RuntimeError(
                "No LLM configured -- set GROQ_API_KEYS to use Auto Judge."
            )

        if phase_cb:
            phase_cb(PHASE_AUTO_JUDGING)

        existing = {
            (j.query_id, j.vector_id): j
            for j in self._judgments.get_for_dataset(project_id)
        }

        # One work item per (query, result) still needing a label.
        work: list[tuple[str, str, int, str]] = []
        for entry in self.judging_queue(project_id):
            query_text = entry["query"]["query"]
            query_id = entry["query"]["id"]
            for result in entry["results"]:
                vector_id = int(result["vector_id"])
                prior = existing.get((query_id, vector_id))
                if prior is not None:
                    # A human's call is final; a suggestion is only replaced on
                    # an explicit re-run.
                    if prior.source is JudgmentSource.HUMAN or not overwrite_existing:
                        continue
                work.append((query_id, query_text, vector_id, result["text"] or ""))

        total = len(work)
        done = 0
        labelled = 0
        failed = 0
        if progress_cb:
            progress_cb(0, total)

        def classify(item: tuple[str, str, int, str]) -> tuple[str, int, str | None]:
            query_id, query_text, vector_id, text = item
            if should_cancel and should_cancel():
                return query_id, vector_id, None
            return query_id, vector_id, self._classify_one(query_text, text)

        with ThreadPoolExecutor(max_workers=AUTO_JUDGE_CONCURRENCY) as pool:
            for query_id, vector_id, label in pool.map(classify, work):
                done += 1
                if label is None:
                    failed += 1
                else:
                    self._evaluation.judge(
                        project_id, query_id, vector_id, label,
                        source=JudgmentSource.AUTO,
                    )
                    labelled += 1
                if progress_cb:
                    progress_cb(done, total)
                if should_cancel and should_cancel():
                    break

        cancelled = bool(should_cancel and should_cancel())
        logger.info(
            "Auto Judge %s: %d labelled, %d failed, %d/%d processed%s",
            project_id, labelled, failed, done, total,
            " (cancelled)" if cancelled else "",
        )
        return {
            "total": total,
            "processed": done,
            "labelled": labelled,
            "failed": failed,
            "cancelled": cancelled,
        }

    def _classify_one(self, query: str, text: str) -> str | None:
        """One label for one (query, chunk), or None if it could not be obtained.

        Two failure modes, deliberately handled differently:
          * The call FAILED (rate limit, network, 5xx) -- retried with linear
            backoff, because it will very likely succeed shortly. Without this a
            free-tier RPM cap silently turns most of a run into "unusable".
          * The call SUCCEEDED but the reply wasn't one of the three labels --
            retried once; a model that won't comply twice won't comply later,
            and the result is left unjudged rather than guessed at.
        """
        import time

        from omnifile.modules.shared.schemas import Message, Role, TextContent

        excerpt = (text or "").strip()[:AUTO_JUDGE_MAX_CHARS]
        user = f"Query: {query}\nPassage: {excerpt}"
        messages = [
            Message(role=Role.SYSTEM, content=[TextContent(text=_AUTO_JUDGE_PROMPT)]),
            Message(role=Role.USER, content=[TextContent(text=user)]),
        ]

        unusable_replies = 0
        for attempt in range(1, AUTO_JUDGE_MAX_ATTEMPTS + 1):
            try:
                answer = self._judge_llm.generate(messages)
            except Exception as exc:  # noqa: BLE001 - transient; back off and retry
                if attempt == AUTO_JUDGE_MAX_ATTEMPTS:
                    logger.warning("Auto Judge: giving up after %d attempts: %s", attempt, exc)
                    return None
                time.sleep(AUTO_JUDGE_BACKOFF_S * attempt)
                continue

            label = _parse_label(answer.text or "")
            if label is not None:
                return label

            unusable_replies += 1
            logger.warning(
                "Auto Judge: unusable reply %r", (answer.text or "")[:40]
            )
            if unusable_replies >= 2:
                return None
        return None

    def metrics(self, project_id: str) -> dict:
        return self._evaluation.compute(project_id)

    def export(self, project_id: str, fmt: str) -> str:
        return self._exporter.to_csv(project_id, self.metrics(project_id)) if fmt == "csv" \
            else self._exporter.to_json(project_id, self.metrics(project_id))

    # ── query editing ─────────────────────────────────────────────────────
    def _save_queries(self, project_id: str, queries: list[BenchmarkQuery]) -> None:
        path = self._project_dir(project_id) / "queries.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "\n".join(json.dumps(q.to_dict(), ensure_ascii=False) for q in queries) + "\n"
            if queries
            else "",
            encoding="utf-8",
        )

    def list_queries(self, project_id: str) -> list[BenchmarkQuery]:
        return self._datasets.load_queries(project_id)

    def update_query(self, project_id: str, query_id: str, text: str) -> BenchmarkQuery | None:
        """Edit a query's wording, keeping its grounding and judgments intact."""
        queries = self._datasets.load_queries(project_id)
        updated: BenchmarkQuery | None = None
        out: list[BenchmarkQuery] = []
        for query in queries:
            if query.id == query_id:
                updated = BenchmarkQuery(
                    id=query.id,
                    query=text.strip() or query.query,
                    category=query.category,
                    tags=query.tags,
                    source_vector_id=query.source_vector_id,
                    source_path=query.source_path,
                    source_excerpt=query.source_excerpt,
                )
                out.append(updated)
            else:
                out.append(query)
        if updated is not None:
            self._save_queries(project_id, out)
        return updated

    def delete_query(self, project_id: str, query_id: str) -> None:
        queries = [q for q in self._datasets.load_queries(project_id) if q.id != query_id]
        self._save_queries(project_id, queries)

    def add_query(self, project_id: str, text: str) -> BenchmarkQuery:
        """Add a hand-written query (no source grounding, so nothing is pre-seeded)."""
        queries = self._datasets.load_queries(project_id)
        query = BenchmarkQuery(
            id=f"q{len(queries) + 1:04d}", query=text.strip(), tags=["manual"]
        )
        self._save_queries(project_id, queries + [query])
        return query


# Every word here is paid for on every call, so it says only what is needed to
# constrain the output. No reasoning, no explanation, no restating the input.
_AUTO_JUDGE_PROMPT = (
    "Rate how well the passage answers the query.\n"
    "Reply with exactly one of: Highly Relevant, Relevant, Not Relevant.\n"
    "No other words."
)

# Longest first: "Not Relevant" must not be matched as "Relevant".
_LABELS_BY_TEXT = [
    ("highly relevant", Label.HIGHLY_RELEVANT.value),
    ("not relevant", Label.NOT_RELEVANT.value),
    ("relevant", Label.RELEVANT.value),
]


def _parse_label(raw: str) -> str | None:
    """Map a model reply to one of the three labels, or None if it isn't one.

    Tolerates surrounding punctuation/case but nothing more: an answer that
    isn't clearly one label is a failure to retry, not something to guess at.
    """
    text = re.sub(r"[^a-z ]", " ", (raw or "").lower())
    text = " ".join(text.split())
    if not text:
        return None
    for needle, label in _LABELS_BY_TEXT:
        if needle in text:
            return label
    return None


def _clean_query(raw: str) -> str:
    """Strip the wrapping an LLM tends to add around a one-line answer."""
    text = (raw or "").strip().splitlines()[0] if raw.strip() else ""
    text = text.strip().strip('"').strip()
    # Drop a leading "1." / "- " list marker.
    return re.sub(r"^\s*(?:\d+[.)]|[-*])\s*", "", text).strip()
