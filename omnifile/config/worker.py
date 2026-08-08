"""
Worker runtime configuration.

Purpose:
    Central, implementation-detached configuration for the indexing worker
    runtime: poll cadence, per-stage worker counts, batch sizes, and timeouts.

Where it fits in the pipeline:
    Read-only tuning object for the worker runtime. It changes *how fast* /
    *how many* the pipeline runs, never *what* it does.

Depended on by:
    - modules/text_indexing/application/factory.py  (builds the engine from this)
    - modules/text_indexing/application/stage_workers.py (Extraction/Embedding/Storage)
    - modules/text_indexing/application/worker_orchestrator.py (poll cadence, thread counts)
    - modules/text_indexing/application/discovery_producer.py (DiscoveryProducer)
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from omnifile.config.timeouts import (
    DEFAULT_EMBED_TIMEOUT_S,
    DEFAULT_EXTRACT_TIMEOUT_S,
    DEFAULT_IMAGE_ANALYSIS_TIMEOUT_S,
    DEFAULT_STORE_TIMEOUT_S,
)


@dataclass
class WorkerConfig:
    """
    Responsibility:
        Hold tunable parameters for the worker runtime and stage workers.

    Collaborators:
        Read (never mutated) by the text_indexing factory/engine, the
        WorkerOrchestrator, the stage workers, and the DiscoveryProducer.

    Expected lifecycle:
        Built once at worker-runtime startup (from env / config file) and passed
        by reference to every worker; immutable for the run.
    """

    # Keep values out of source; load them from configuration at startup.
    # Single PostgreSQL database backing every store the text_indexing factory
    # wires (modules/text_indexing/application/factory.py): the job queue and
    # artifact buffers, the permanent metadata/chunks tables, and the pgvector
    # embeddings table.
    # No credentials in source: the connection string is read from the
    # METADATA_DATABASE_URL environment variable at startup, e.g.
    #   postgresql://USER:PASSWORD@localhost:5432/omnifile_test
    # It stays None if the variable is unset (callers can inject one explicitly).
    metadata_database_url: str | None = field(
        default_factory=lambda: os.environ.get("METADATA_DATABASE_URL")
    )

    # Poll cadence: idle wait (seconds) a stage worker sleeps when no job is claimable.
    poll_interval_seconds: float = 1.0

    # Discovery skips a file whose mtime is more recent than this many seconds
    # ago -- it may still be mid-write (a plain in-place overwrite, not
    # necessarily an atomic temp-file-then-rename save). Picked up on the next
    # scan once it settles.
    #
    # Defaults OFF (0 = disabled). This pipeline is a one-shot manual scan
    # (Add folder / Sync now), not a continuously-running watcher -- the
    # scenario this guards against (catching a file mid-keystroke-by-
    # keystroke edit) mostly applies to a live watcher reacting to every save
    # event, which this codebase doesn't have. A nonzero default here instead
    # made the common case worse: click Sync right after finishing an edit,
    # and the file you just saved silently doesn't show up for several
    # seconds. Set explicitly (e.g. by a future live-watcher caller) rather
    # than defaulted on.
    discovery_debounce_seconds: float = 0.0

    # Per-stage worker counts (how many concurrent run_once loops per stage).
    extract_workers: int = 1
    image_analysis_workers: int = 2
    embed_workers: int = 1
    store_workers: int = 1

    # How many chunks the EmbeddingWorker embeds per EmbeddingService call.
    embed_batch_size: int = 32

    # Stuck-detection budgets (seconds) shared with the scheduler; a job sitting in
    # a '*-ing' state longer than these is considered stuck and recovered. Defaults
    # come from omnifile.config.timeouts so the worker and scheduler cannot drift.
    extract_timeout_s: float = DEFAULT_EXTRACT_TIMEOUT_S
    image_analysis_timeout_s: float = DEFAULT_IMAGE_ANALYSIS_TIMEOUT_S
    embed_timeout_s: float = DEFAULT_EMBED_TIMEOUT_S
    store_timeout_s: float = DEFAULT_STORE_TIMEOUT_S

    # Model the EmbeddingService loads for text embedding.
    embedding_model_name: str = "sentence-transformers/all-MiniLM-L6-v2"

    # NOTE: defaults above are safe for local runs; production values are loaded
    # from env / config file at startup (see apps/worker/main.py) and passed here,
    # so no secrets or environment-specific paths are hard-coded in source.
