"""Port: persist retrieval runs and computed metrics.

Retrieval results are captured per query so a run is reproducible and can be
judged offline. ``latest_results`` returns the most recent captured results per
query -- what the evaluation joins against the judgments.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from omnifile.modules.benchmark.domain.entities import RunResult


class IRunStore(Protocol):
    def record_results(
        self, dataset_id: str, result: "RunResult", retrieval_config: dict
    ) -> None:
        """Append the results captured for one query (append-only history)."""
        ...

    def latest_results(self, dataset_id: str) -> "dict[str, RunResult]":
        """Map query_id -> most recently captured RunResult for that query."""
        ...

    def latest_results_by_strategy(self, dataset_id: str) -> "dict[str, dict[str, RunResult]]":
        """Map strategy -> query_id -> most recently captured RunResult.

        Judgments are strategy-independent, so keeping captures separated this
        way lets one labelling pass score every retrieval strategy.
        """
        ...

    def save_metrics(self, dataset_id: str, metrics: dict) -> None:
        """Persist the latest computed metrics snapshot for the dataset."""
        ...

    def load_metrics(self, dataset_id: str) -> "dict | None":
        """The last saved metrics snapshot, or None if never computed."""
        ...
