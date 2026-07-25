"""Benchmark runtime configuration.

Centralises where benchmark data lives and the evaluation parameters, detached
from implementation like every other config in ``omnifile/config``. All data is
file-based under the repo-root ``benchmarks/`` directory (see benchmarks/README.md).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _default_benchmarks_dir() -> Path:
    """Repo-root ``benchmarks/`` unless overridden by ``BENCHMARKS_DIR``.

    This file is ``omnifile/config/benchmark.py`` -- parents[2] is the repo root.
    """
    env = os.environ.get("BENCHMARKS_DIR")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / "benchmarks"


@dataclass
class BenchmarkConfig:
    """Tunables for the benchmark harness.

    ``k_values`` are the cutoffs Precision@k / Hit Rate@k are reported at.
    ``default_top_k`` is how many results retrieval returns per query when the
    caller doesn't override it.
    """

    benchmarks_dir: Path = field(default_factory=_default_benchmarks_dir)
    active_dataset: str = "omnifile_cv_corpus"
    default_top_k: int = 10
    k_values: tuple[int, ...] = (1, 3, 5, 10)

    @property
    def datasets_dir(self) -> Path:
        return self.benchmarks_dir / "datasets"

    @property
    def runs_dir(self) -> Path:
        return self.benchmarks_dir / "runs"

    @property
    def judgments_dir(self) -> Path:
        return self.benchmarks_dir / "judgments"

    @property
    def exports_dir(self) -> Path:
        return self.benchmarks_dir / "exports"
