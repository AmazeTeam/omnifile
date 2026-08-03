"""Evaluation: join captured results with human judgments -> metrics.

Records a judgment (upsert), and computes the aggregate metrics (Precision@k,
Hit Rate@k, MRR, overall score, and the text/image/hybrid breakdown) from the
latest captured results per query. Never auto-labels: a result with no human
judgment is treated as not-relevant for scoring and reported as unjudged.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from omnifile.modules.benchmark.domain.entities import (
    Judgment,
    JudgmentSource,
    Label,
    QueryCategory,
)
from omnifile.modules.benchmark.domain.metrics import QueryEval, aggregate

if TYPE_CHECKING:
    from omnifile.config.benchmark import BenchmarkConfig
    from omnifile.modules.benchmark.contracts.dataset_store import IDatasetStore
    from omnifile.modules.benchmark.contracts.judgment_store import IJudgmentStore
    from omnifile.modules.benchmark.contracts.run_store import IRunStore


class EvaluationService:
    def __init__(
        self,
        dataset_store: "IDatasetStore",
        judgment_store: "IJudgmentStore",
        run_store: "IRunStore",
        config: "BenchmarkConfig",
    ) -> None:
        self._datasets = dataset_store
        self._judgments = judgment_store
        self._runs = run_store
        self._config = config

    def judge(
        self,
        dataset_id: str,
        query_id: str,
        vector_id: int,
        label: str,
        source: JudgmentSource = JudgmentSource.HUMAN,
    ) -> Judgment:
        """Record (or overwrite) a relevance label for one retrieved chunk.

        A human judgement always supersedes a pre-seeded one, because the store
        is latest-write-wins and this is written after generation.
        """
        judgment = Judgment(
            dataset_id=dataset_id,
            query_id=query_id,
            vector_id=vector_id,
            label=Label.from_value(label),
            judged_at=datetime.now(timezone.utc).isoformat(),
            source=source,
        )
        self._judgments.upsert(judgment)
        return judgment

    def judgments_for_query(self, dataset_id: str, query_id: str) -> dict[int, str]:
        """vector_id -> label string, for prefilling the UI toggles."""
        return {
            vector_id: judgment.label.value
            for vector_id, judgment in self._judgments.get_for_query(dataset_id, query_id).items()
        }

    def _evals_for(self, dataset_id: str, results: dict) -> list[QueryEval]:
        """Join captured results with judgments into per-query metric inputs."""
        queries = {q.id: q for q in self._datasets.load_queries(dataset_id)}
        judged: dict[tuple[str, int], Judgment] = {
            (j.query_id, j.vector_id): j
            for j in self._judgments.get_for_dataset(dataset_id)
        }

        evals: list[QueryEval] = []
        for query_id, query in queries.items():
            run = results.get(query_id)
            if run is None:
                # Never retrieved yet: contributes to coverage totals only.
                evals.append(QueryEval(query_id=query_id, category=query.category.bucket))
                continue

            relevances: list[bool] = []
            gains: list[int] = []
            num_judged = 0
            num_human = 0
            for item in run.results:
                judgment = judged.get((query_id, item.vector_id))
                if judgment is not None:
                    num_judged += 1
                    if judgment.source is JudgmentSource.HUMAN:
                        num_human += 1
                relevances.append(bool(judgment and judgment.label.is_relevant))
                gains.append(judgment.label.gain if judgment else 0)

            evals.append(
                QueryEval(
                    query_id=query_id,
                    category=query.category.bucket,
                    relevances=relevances,
                    gains=gains,
                    num_results=len(run.results),
                    num_judged=num_judged,
                    num_human_judged=num_human,
                )
            )
        return evals

    def compute(self, dataset_id: str) -> dict:
        """Metrics from the latest captured results, per retrieval strategy.

        Judgments are keyed by (query, chunk) and so are strategy-independent:
        one labelling pass scores dense, sparse and hybrid alike. ``strategies``
        therefore comes free, and ``overall`` reports the best-covered one
        (hybrid when present) for the headline number.
        """
        by_strategy = self._runs.latest_results_by_strategy(dataset_id)

        strategies: dict[str, dict] = {}
        for strategy, results in by_strategy.items():
            block = aggregate(self._evals_for(dataset_id, results), self._config.k_values)
            strategies[strategy] = block

        # The headline block: hybrid if it has been run, else whichever
        # strategy has the most judged queries.
        primary = "hybrid" if "hybrid" in strategies else (
            max(strategies, key=lambda s: strategies[s]["coverage"]["judged_queries"])
            if strategies
            else None
        )
        metrics = dict(strategies[primary]) if primary else aggregate([], self._config.k_values)
        metrics["primary_strategy"] = primary
        metrics["strategies"] = strategies
        metrics["dataset_id"] = dataset_id
        metrics["computed_at"] = datetime.now(timezone.utc).isoformat()
        self._runs.save_metrics(dataset_id, metrics)
        return metrics
