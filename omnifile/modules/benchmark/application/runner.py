"""Benchmark runner: drives the REAL retrieval pipeline.

Picks a query and runs OmniFile's own ``ISearchService`` -- the exact hybrid
dense+BM25+RRF retrieval the Search screen uses -- then captures the ranked
results (with citations resolved from MetadataDB, mirroring the /search route).
The benchmark observes the real pipeline; it never re-implements retrieval.
"""
from __future__ import annotations

import logging
import random
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from omnifile.modules.benchmark.domain.entities import RetrievedItem, RunResult
from omnifile.modules.shared.schemas import Query, SearchStrategy

if TYPE_CHECKING:
    from omnifile.config.benchmark import BenchmarkConfig
    from omnifile.modules.benchmark.contracts.dataset_store import IDatasetStore
    from omnifile.modules.benchmark.contracts.judgment_store import IJudgmentStore
    from omnifile.modules.benchmark.contracts.run_store import IRunStore
    from omnifile.modules.benchmark.domain.entities import BenchmarkQuery
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService
    from omnifile.modules.shared.schemas import SearchResult

logger = logging.getLogger(__name__)


class BenchmarkRunner:
    def __init__(
        self,
        search_service: "ISearchService",
        metadata_db: "MetadataDB",
        dataset_store: "IDatasetStore",
        run_store: "IRunStore",
        config: "BenchmarkConfig",
    ) -> None:
        self._search = search_service
        self._metadata_db = metadata_db
        self._datasets = dataset_store
        self._runs = run_store
        self._config = config
        # job_id -> path cache, same idea as AnswerService._path_for.
        self._path_cache: dict[str, str | None] = {}

    def random_query(
        self,
        dataset_id: str,
        prefer_unjudged: bool = False,
        judgment_store: "IJudgmentStore | None" = None,
    ) -> "BenchmarkQuery | None":
        """Pick one random query. When ``prefer_unjudged`` and a judgment store
        is supplied, prefer queries that have no judgments yet (so a labeling
        session naturally covers new ground before repeating)."""
        queries = self._datasets.load_queries(dataset_id)
        if not queries:
            return None
        if prefer_unjudged and judgment_store is not None:
            unjudged = [
                q for q in queries
                if not judgment_store.get_for_query(dataset_id, q.id)
            ]
            if unjudged:
                return random.choice(unjudged)
        return random.choice(queries)

    def run_query(
        self,
        dataset_id: str,
        query_id: str,
        top_k: int | None = None,
        strategy: str = "hybrid",
    ) -> "RunResult | None":
        """Run retrieval for one query, capture the ranked results, persist them."""
        query = self._datasets.get_query(dataset_id, query_id)
        if query is None:
            return None

        effective_top_k = top_k or self._config.default_top_k
        results = self._search.search(
            Query(
                text=query.query,
                top_k=effective_top_k,
                strategy=SearchStrategy(strategy),
            )
        )

        items = [self._to_item(r) for r in results]
        run_result = RunResult(
            query_id=query_id,
            results=items,
            strategy=strategy,
            top_k=effective_top_k,
            ran_at=datetime.now(timezone.utc).isoformat(),
        )
        self._runs.record_results(
            dataset_id,
            run_result,
            retrieval_config={
                "strategy": strategy,
                "top_k": effective_top_k,
            },
        )
        logger.info(
            "Benchmark run: query %s -> %d result(s) [%s]",
            query_id, len(items), strategy,
        )
        return run_result

    def _to_item(self, result: "SearchResult") -> RetrievedItem:
        return RetrievedItem(
            rank=result.rank,
            vector_id=result.vector_id,
            job_id=result.job_id,
            score=result.score,
            text=result.text,
            source_kind=result.source_kind,
            image_index=result.image_index,
            page_number=result.page_number,
            section_title=result.section_title,
            path=self._path_for(result.job_id),
            sources=result.sources,
        )

    def _path_for(self, job_id: str) -> str | None:
        if job_id not in self._path_cache:
            record = self._metadata_db.get_by_job_id(job_id)
            path = record.basic.path if record and record.basic else None
            self._path_cache[job_id] = str(path) if path else None
        return self._path_cache[job_id]
