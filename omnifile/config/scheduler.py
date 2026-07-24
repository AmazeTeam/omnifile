"""
Scheduler / housekeeping runtime configuration.

Purpose:
    Implementation-detached tuning for the maintenance runtime: how often to
    sweep, and the per-stage timeouts used to detect "stuck" jobs.

Where it fits in the pipeline:
    Read-only tuning object for the HousekeepingWorker and the scheduler loop.

Depended on by:
    - apps/scheduler/main.py         (scheduler loop)
    - apps/scheduler/housekeeping.py (HousekeepingWorker)
"""
from __future__ import annotations

from dataclasses import dataclass

from omnifile.config.timeouts import (
    DEFAULT_EMBED_TIMEOUT_S,
    DEFAULT_EXTRACT_TIMEOUT_S,
    DEFAULT_IMAGE_ANALYSIS_TIMEOUT_S,
    DEFAULT_STORE_TIMEOUT_S,
)


@dataclass
class SchedulerConfig:
    """
    Responsibility:
        Hold tunable parameters for the maintenance runtime.

    Collaborators:
        Read by the scheduler loop and HousekeepingWorker.

    Expected lifecycle:
        Built once at scheduler startup; immutable for the run.
    """

    # How often the scheduler loop invokes HousekeepingWorker.sweep().
    sweep_interval_seconds: float = 60.0

    # How long a job's buffered artifacts are kept after it reaches 'done' before
    # the cleanup pass deletes them from the metadata/chunks/vector buffers.
    done_retention_seconds: float = 3600.0

    # Stuck detection: a job left in a '*-ing' state longer than the matching
    # budget is considered stuck and reset to its 'queued_*' state (bounded by
    # retries). Defaults come from omnifile.config.timeouts, shared with the
    # worker's per-stage timeouts so the two runtimes cannot drift apart.
    extract_timeout_s: float = DEFAULT_EXTRACT_TIMEOUT_S
    image_analysis_timeout_s: float = DEFAULT_IMAGE_ANALYSIS_TIMEOUT_S
    embed_timeout_s: float = DEFAULT_EMBED_TIMEOUT_S
    store_timeout_s: float = DEFAULT_STORE_TIMEOUT_S

    # NOTE: defaults above are safe for local runs; production values are loaded
    # from env / config file at scheduler startup (see apps/scheduler/main.py).
