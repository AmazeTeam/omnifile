"""Evaluation: join captured results with human judgments -> metrics.

Records a judgment (upsert), and computes the aggregate metrics (Precision@k,
Hit Rate@k, MRR, overall score, and the text/image/hybrid breakdown) from the
latest captured results per query. Never auto-labels: a result with no human
judgment is treated as not-relevant for scoring and reported as unjudged.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from omnifile.modules.benchmark.domain.entities import Judgment, Label, QueryCategory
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

    def judge(self, dataset_id: str, query_id: str, vector_id: int, label: str) -> Judgment:
        """Record (or overwrite) a relevance label for one retrieved chunk."""
        judgment = Judgment(
            dataset_id=dataset_id,
            query_id=query_id,
            vector_id=vector_id,
            label=Label.from_value(label),
            judged_at=datetime.now(timezone.utc).isoformat(),
        )
        self._judgments.upsert(judgment)
        return judgment

    def judgments_for_query(self, dataset_id: str, query_id: str) -> dict[int, str]:
        """vector_id -> label string, for prefilling the UI toggles."""
        return {
            vector_id: judgment.label.value
            for vector_id, judgment in self._judgments.get_for_query(dataset_id, query_id).items()
        }

    def compute(self, dataset_id: str) -> dict:
        """Build per-query evals from latest results + judgments, aggregate, persist."""
        queries = {q.id: q for q in self._datasets.load_queries(dataset_id)}
        latest = self._runs.latest_results(dataset_id)

        # (query_id, vector_id) -> Label
        judged: dict[tuple[str, int], Label] = {
            (j.query_id, j.vector_id): j.label
            for j in self._judgments.get_for_dataset(dataset_id)
        }

        evals: list[QueryEval] = []
        for query_id, query in queries.items():
            run = latest.get(query_id)
            if run is None:
                # Never retrieved yet: contributes to coverage totals only.
                evals.append(QueryEval(query_id=query_id, category=query.category.bucket))
                continue

            relevances: list[bool] = []
            num_judged = 0
            for item in run.results:
                label = judged.get((query_id, item.vector_id))
                if label is not None:
                    num_judged += 1
                relevances.append(bool(label and label.is_relevant))

            evals.append(
                QueryEval(
                    query_id=query_id,
                    category=query.category.bucket,
                    relevances=relevances,
                    num_results=len(run.results),
                    num_judged=num_judged,
                )
            )

        metrics = aggregate(evals, self._config.k_values)
        metrics["dataset_id"] = dataset_id
        metrics["computed_at"] = datetime.now(timezone.utc).isoformat()
        self._runs.save_metrics(dataset_id, metrics)
        return metrics
