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

    # TODO (implementation): declare fields, e.g.
    #   sweep_interval_seconds: float
    #   done_retention_seconds: float          # how long to keep 'done' job artifacts
    #   extract_timeout_s / embed_timeout_s / store_timeout_s: float  # stuck detection
    
    # How often the scheduler loop invokes HousekeepingWorker.sweep().
    sweep_interval_seconds: float = 60.0

    # How long a job's buffered artifacts are kept after it reaches 'done' before
    # the cleanup pass deletes them from the metadata/chunks/vector buffers.
    done_retention_seconds: float = 3600.0

    # Stuck detection: a job left in a '*-ing' state longer than the matching
    # budget is considered stuck and reset to its 'queued_*' state (bounded by
    # retries). Kept in step with the worker's per-stage timeouts.
    extract_timeout_s: float = 300.0
    embed_timeout_s: float = 300.0
    store_timeout_s: float = 120.0

    # NOTE: defaults above are safe for local runs; production values are loaded
    # from env / config file at scheduler startup (see apps/scheduler/main.py).
