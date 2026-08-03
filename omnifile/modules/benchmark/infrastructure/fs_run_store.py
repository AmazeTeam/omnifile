"""Filesystem run store.

Per dataset, under ``benchmarks/runs/<dataset_id>/``:
    results.jsonl -- append-only history of captured retrieval results (one line
                     per query run; the last line for a query is the latest)
    run.json      -- retrieval config + timestamps for the run session
    metrics.json  -- the latest computed metrics snapshot

Keeping one folder per dataset (rather than per single-query click) keeps the
history append-only and readable while still capturing every run for reproducibility.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from omnifile.modules.benchmark.domain.entities import RunResult

if TYPE_CHECKING:
    from omnifile.config.benchmark import BenchmarkConfig

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class FsRunStore:
    """Reads/writes captured retrieval results and metrics under benchmarks/runs."""

    def __init__(self, config: "BenchmarkConfig") -> None:
        self._config = config

    def _dir(self, dataset_id: str):
        return self._config.runs_dir / dataset_id

    def record_results(
        self, dataset_id: str, result: RunResult, retrieval_config: dict
    ) -> None:
        run_dir = self._dir(dataset_id)
        run_dir.mkdir(parents=True, exist_ok=True)

        result.ran_at = result.ran_at or _now()
        with (run_dir / "results.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(result.to_dict(), ensure_ascii=False) + "\n")

        # Refresh the run metadata (retrieval config + last activity).
        meta_path = run_dir / "run.json"
        meta = {"dataset_id": dataset_id, "retrieval_config": retrieval_config}
        if meta_path.exists():
            try:
                existing = json.loads(meta_path.read_text(encoding="utf-8"))
                meta["created_at"] = existing.get("created_at", result.ran_at)
            except json.JSONDecodeError:
                meta["created_at"] = result.ran_at
        else:
            meta["created_at"] = result.ran_at
        meta["updated_at"] = result.ran_at
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    def _iter_results(self, dataset_id: str):
        path = self._dir(dataset_id) / "results.jsonl"
        if not path.exists():
            return
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                yield RunResult.from_dict(json.loads(line))
            except (json.JSONDecodeError, KeyError, ValueError):
                logger.warning("Skipping malformed run result line in %s", path)

    def latest_results(self, dataset_id: str) -> dict[str, RunResult]:
        """Most recent capture per query, regardless of strategy."""
        latest: dict[str, RunResult] = {}
        for result in self._iter_results(dataset_id):
            latest[result.query_id] = result  # later lines overwrite earlier ones
        return latest

    def latest_results_by_strategy(self, dataset_id: str) -> dict[str, dict[str, RunResult]]:
        """Most recent capture per (strategy, query).

        Keeping strategies separate is what lets one set of judgments score
        dense, sparse and hybrid independently -- the judgments say whether a
        CHUNK is relevant to a QUERY, which is true no matter which retriever
        surfaced it.
        """
        latest: dict[str, dict[str, RunResult]] = {}
        for result in self._iter_results(dataset_id):
            latest.setdefault(result.strategy, {})[result.query_id] = result
        return latest

    def save_metrics(self, dataset_id: str, metrics: dict) -> None:
        run_dir = self._dir(dataset_id)
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "metrics.json").write_text(
            json.dumps(metrics, indent=2), encoding="utf-8"
        )

    def load_metrics(self, dataset_id: str) -> dict | None:
        path = self._dir(dataset_id) / "metrics.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
