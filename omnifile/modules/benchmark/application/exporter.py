"""Export computed metrics (and the judgments behind them) to JSON / CSV.

Writes into ``benchmarks/exports/`` and returns the path. JSON is the full
metrics document; CSV is a flat, spreadsheet-friendly table of one row per
(scope, metric, k, value) so overall and per-category numbers line up in columns.
"""
from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from omnifile.config.benchmark import BenchmarkConfig

_SCOPES = ("overall", "text", "image", "hybrid")


class BenchmarkExporter:
    def __init__(self, config: "BenchmarkConfig") -> None:
        self._config = config

    def _stamp(self, dataset_id: str, ext: str):
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self._config.exports_dir.mkdir(parents=True, exist_ok=True)
        return self._config.exports_dir / f"{dataset_id}__metrics__{ts}.{ext}"

    def to_json(self, dataset_id: str, metrics: dict) -> str:
        path = self._stamp(dataset_id, "json")
        path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
        return str(path)

    def to_csv(self, dataset_id: str, metrics: dict) -> str:
        path = self._stamp(dataset_id, "csv")
        rows = self._flatten(metrics)
        with path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["scope", "metric", "k", "value", "num_queries"])
            writer.writerows(rows)
        return str(path)

    def _flatten(self, metrics: dict) -> list[list]:
        rows: list[list] = []
        for scope in _SCOPES:
            block = metrics["overall"] if scope == "overall" else metrics["breakdown"].get(scope, {})
            if not block:
                continue
            n = block.get("num_queries", 0)
            for k, value in block.get("precision_at_k", {}).items():
                rows.append([scope, "precision_at_k", k, round(value, 4), n])
            for k, value in block.get("hit_rate_at_k", {}).items():
                rows.append([scope, "hit_rate_at_k", k, round(value, 4), n])
            rows.append([scope, "mrr", "", round(block.get("mrr", 0.0), 4), n])
            if scope == "overall":
                rows.append([scope, "score", "", round(block.get("score", 0.0), 4), n])
        return rows
