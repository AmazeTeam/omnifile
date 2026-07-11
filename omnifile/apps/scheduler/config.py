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
    pass
