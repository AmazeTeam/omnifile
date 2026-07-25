"""JSONL/filesystem dataset store.

Reads ``benchmarks/datasets/<id>/dataset.json`` and ``queries.jsonl``. Queries
are the only required file; ``dataset.json`` is optional metadata.
"""
from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from omnifile.modules.benchmark.domain.entities import BenchmarkQuery

if TYPE_CHECKING:
    from omnifile.config.benchmark import BenchmarkConfig

logger = logging.getLogger(__name__)


class JsonlDatasetStore:
    """Reads datasets from the benchmarks directory tree."""

    def __init__(self, config: "BenchmarkConfig") -> None:
        self._config = config

    def list_datasets(self) -> list[dict]:
        datasets_dir = self._config.datasets_dir
        if not datasets_dir.exists():
            return []
        out: list[dict] = []
        for child in sorted(datasets_dir.iterdir()):
            if not child.is_dir() or not (child / "queries.jsonl").exists():
                continue
            meta = self._read_meta(child.name)
            meta.setdefault("id", child.name)
            meta["num_queries"] = len(self.load_queries(child.name))
            out.append(meta)
        return out

    def load_dataset(self, dataset_id: str) -> dict:
        meta = self._read_meta(dataset_id)
        meta.setdefault("id", dataset_id)
        meta["num_queries"] = len(self.load_queries(dataset_id))
        return meta

    def load_queries(self, dataset_id: str) -> list[BenchmarkQuery]:
        path = self._config.datasets_dir / dataset_id / "queries.jsonl"
        if not path.exists():
            return []
        queries: list[BenchmarkQuery] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                queries.append(BenchmarkQuery.from_dict(json.loads(line)))
            except (json.JSONDecodeError, KeyError):
                logger.warning("Skipping malformed query line in %s: %r", path, line[:120])
        return queries

    def get_query(self, dataset_id: str, query_id: str) -> BenchmarkQuery | None:
        for query in self.load_queries(dataset_id):
            if query.id == query_id:
                return query
        return None

    def _read_meta(self, dataset_id: str) -> dict:
        path = self._config.datasets_dir / dataset_id / "dataset.json"
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            logger.warning("Malformed dataset.json for %s", dataset_id)
            return {}
