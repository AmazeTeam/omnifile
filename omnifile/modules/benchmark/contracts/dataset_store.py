"""Port: read benchmark datasets and their queries.

A dataset is a folder under ``benchmarks/datasets/`` with a ``dataset.json``
(metadata) and a ``queries.jsonl`` (the queries -- no ground truth). Any source
that can satisfy this port (JSONL today, a public BEIR loader later) plugs into
the same runner/evaluation/UI unchanged.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from omnifile.modules.benchmark.domain.entities import BenchmarkQuery


class IDatasetStore(Protocol):
    def list_datasets(self) -> list[dict]:
        """Metadata dict per available dataset (id, name, num_queries, ...)."""
        ...

    def load_dataset(self, dataset_id: str) -> dict:
        """The dataset's ``dataset.json`` metadata."""
        ...

    def load_queries(self, dataset_id: str) -> "list[BenchmarkQuery]":
        """All queries for the dataset, in file order."""
        ...

    def get_query(self, dataset_id: str, query_id: str) -> "BenchmarkQuery | None":
        """One query by id, or None if it does not exist."""
        ...
