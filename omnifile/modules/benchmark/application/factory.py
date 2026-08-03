"""Composition root for the benchmark module.

Wires the JSONL/filesystem adapters, the runner (over the app's live
``ISearchService`` + ``MetadataDB``), evaluation, and exporter into a single
``BenchmarkService``. Called once by apps/api at startup.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from omnifile.config.benchmark import BenchmarkConfig
    from omnifile.modules.benchmark.application.service import BenchmarkService
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService


def build_benchmark_service(
    search_service: "ISearchService",
    metadata_db: "MetadataDB",
    config: "Optional[BenchmarkConfig]" = None,
) -> "BenchmarkService":
    """Build a ready-to-use BenchmarkService over the live search + metadata layers."""
    from omnifile.config.benchmark import BenchmarkConfig
    from omnifile.modules.benchmark.application.evaluation import EvaluationService
    from omnifile.modules.benchmark.application.exporter import BenchmarkExporter
    from omnifile.modules.benchmark.application.runner import BenchmarkRunner
    from omnifile.modules.benchmark.application.service import BenchmarkService
    from omnifile.modules.benchmark.infrastructure.fs_run_store import FsRunStore
    from omnifile.modules.benchmark.infrastructure.jsonl_dataset_store import (
        JsonlDatasetStore,
    )
    from omnifile.modules.benchmark.infrastructure.jsonl_judgment_store import (
        JsonlJudgmentStore,
    )

    config = config or BenchmarkConfig()
    dataset_store = JsonlDatasetStore(config)
    judgment_store = JsonlJudgmentStore(config)
    run_store = FsRunStore(config)

    runner = BenchmarkRunner(search_service, metadata_db, dataset_store, run_store, config)
    evaluation = EvaluationService(dataset_store, judgment_store, run_store, config)
    exporter = BenchmarkExporter(config)

    return BenchmarkService(
        config, dataset_store, judgment_store, run_store, runner, evaluation, exporter
    )


def build_corpus_eval_service(
    worker_config,
    embedder=None,
    llm_client=None,
    judge_llm_client=None,
    config: "Optional[BenchmarkConfig]" = None,
):
    """Build the user-corpus evaluation service over the same JSONL stores.

    ``embedder`` should be the process's already-loaded embedding model, and
    ``llm_client`` the configured chat client (query generation needs it; the
    rest of the service works without one).
    """
    from omnifile.config.benchmark import BenchmarkConfig
    from omnifile.modules.benchmark.application.corpus_eval import CorpusEvalService
    from omnifile.modules.benchmark.application.evaluation import EvaluationService
    from omnifile.modules.benchmark.application.exporter import BenchmarkExporter
    from omnifile.modules.benchmark.infrastructure.fs_run_store import FsRunStore
    from omnifile.modules.benchmark.infrastructure.jsonl_dataset_store import (
        JsonlDatasetStore,
    )
    from omnifile.modules.benchmark.infrastructure.jsonl_judgment_store import (
        JsonlJudgmentStore,
    )

    config = config or BenchmarkConfig()
    dataset_store = JsonlDatasetStore(config)
    judgment_store = JsonlJudgmentStore(config)
    run_store = FsRunStore(config)

    return CorpusEvalService(
        config=config,
        worker_config=worker_config,
        dataset_store=dataset_store,
        judgment_store=judgment_store,
        run_store=run_store,
        evaluation=EvaluationService(dataset_store, judgment_store, run_store, config),
        exporter=BenchmarkExporter(config),
        embedder=embedder,
        llm_client=llm_client,
        judge_llm_client=judge_llm_client,
    )
