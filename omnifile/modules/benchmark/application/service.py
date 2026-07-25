"""BenchmarkService: the single facade the API layer depends on.

Holds the wired collaborators and exposes the small set of operations the
Benchmark tab needs: list datasets, pick/fetch a query, run retrieval, read/write
judgments, compute metrics, and export. Built once at API startup by the factory.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from omnifile.config.benchmark import BenchmarkConfig
    from omnifile.modules.benchmark.application.evaluation import EvaluationService
    from omnifile.modules.benchmark.application.exporter import BenchmarkExporter
    from omnifile.modules.benchmark.application.runner import BenchmarkRunner
    from omnifile.modules.benchmark.contracts.dataset_store import IDatasetStore
    from omnifile.modules.benchmark.contracts.judgment_store import IJudgmentStore
    from omnifile.modules.benchmark.contracts.run_store import IRunStore
    from omnifile.modules.benchmark.domain.entities import BenchmarkQuery, RunResult


class BenchmarkService:
    def __init__(
        self,
        config: "BenchmarkConfig",
        dataset_store: "IDatasetStore",
        judgment_store: "IJudgmentStore",
        run_store: "IRunStore",
        runner: "BenchmarkRunner",
        evaluation: "EvaluationService",
        exporter: "BenchmarkExporter",
    ) -> None:
        self._config = config
        self._datasets = dataset_store
        self._judgments = judgment_store
        self._runs = run_store
        self._runner = runner
        self._evaluation = evaluation
        self._exporter = exporter

    @property
    def default_dataset(self) -> str:
        return self._config.active_dataset

    # -- datasets & queries -------------------------------------------------
    def list_datasets(self) -> list[dict]:
        return self._datasets.list_datasets()

    def get_query(self, dataset_id: str, query_id: str) -> "BenchmarkQuery | None":
        return self._datasets.get_query(dataset_id, query_id)

    def random_query(self, dataset_id: str, prefer_unjudged: bool = False) -> "BenchmarkQuery | None":
        return self._runner.random_query(
            dataset_id, prefer_unjudged=prefer_unjudged, judgment_store=self._judgments
        )

    # -- retrieval ----------------------------------------------------------
    def run_query(
        self, dataset_id: str, query_id: str, top_k: int | None = None, strategy: str = "hybrid"
    ) -> "RunResult | None":
        return self._runner.run_query(dataset_id, query_id, top_k=top_k, strategy=strategy)

    # -- judgments ----------------------------------------------------------
    def judge(self, dataset_id: str, query_id: str, vector_id: int, label: str):
        return self._evaluation.judge(dataset_id, query_id, vector_id, label)

    def judgments_for_query(self, dataset_id: str, query_id: str) -> dict[int, str]:
        return self._evaluation.judgments_for_query(dataset_id, query_id)

    # -- metrics & export ---------------------------------------------------
    def metrics(self, dataset_id: str) -> dict:
        return self._evaluation.compute(dataset_id)

    def export(self, dataset_id: str, fmt: str) -> str:
        metrics = self._evaluation.compute(dataset_id)
        if fmt == "csv":
            return self._exporter.to_csv(dataset_id, metrics)
        return self._exporter.to_json(dataset_id, metrics)
