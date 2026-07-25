"""Append-only JSONL judgment store.

One file per dataset: ``benchmarks/judgments/<dataset_id>.jsonl``. ``upsert``
appends a line; reads fold the file so the last line per (query_id, vector_id)
key wins. Append-only keeps the full labeling history and makes concurrent
single-writer appends safe without locking the whole file.
"""
from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from omnifile.modules.benchmark.domain.entities import Judgment

if TYPE_CHECKING:
    from omnifile.config.benchmark import BenchmarkConfig

logger = logging.getLogger(__name__)


class JsonlJudgmentStore:
    """Persists relevance judgments as append-only JSONL, latest-write-wins."""

    def __init__(self, config: "BenchmarkConfig") -> None:
        self._config = config

    def _path(self, dataset_id: str):
        return self._config.judgments_dir / f"{dataset_id}.jsonl"

    def upsert(self, judgment: Judgment) -> None:
        path = self._path(judgment.dataset_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(judgment.to_dict(), ensure_ascii=False) + "\n")

    def _load_all(self, dataset_id: str) -> dict[tuple[str, int], Judgment]:
        """Fold the append-only file into the latest judgment per key."""
        path = self._path(dataset_id)
        latest: dict[tuple[str, int], Judgment] = {}
        if not path.exists():
            return latest
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                judgment = Judgment.from_dict(json.loads(line))
            except (json.JSONDecodeError, KeyError, ValueError):
                logger.warning("Skipping malformed judgment line in %s", path)
                continue
            latest[(judgment.query_id, judgment.vector_id)] = judgment
        return latest

    def get_for_query(self, dataset_id: str, query_id: str) -> dict[int, Judgment]:
        return {
            vector_id: judgment
            for (qid, vector_id), judgment in self._load_all(dataset_id).items()
            if qid == query_id
        }

    def get_for_dataset(self, dataset_id: str) -> list[Judgment]:
        return list(self._load_all(dataset_id).values())
