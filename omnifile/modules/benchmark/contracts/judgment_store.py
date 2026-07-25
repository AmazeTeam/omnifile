"""Port: persist and read human relevance judgments.

Judgments are the reusable, human-made asset. Keyed by (dataset_id, query_id,
vector_id); the latest write for a key wins, so re-labeling a result overwrites
its prior label rather than double-counting.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from omnifile.modules.benchmark.domain.entities import Judgment


class IJudgmentStore(Protocol):
    def upsert(self, judgment: "Judgment") -> None:
        """Record (or overwrite) the label for one (query, chunk) pair."""
        ...

    def get_for_query(self, dataset_id: str, query_id: str) -> "dict[int, Judgment]":
        """Map vector_id -> latest Judgment for one query."""
        ...

    def get_for_dataset(self, dataset_id: str) -> "list[Judgment]":
        """Every latest judgment for the dataset (deduplicated by key)."""
        ...
