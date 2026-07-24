"""
Shared per-stage timeout budgets.

Purpose:
    Single source of truth for the stuck-detection budgets used by BOTH the
    worker runtime (WorkerConfig) and the scheduler/housekeeping runtime
    (SchedulerConfig). A job left in a '*-ing' state longer than the matching
    budget is considered stuck and recovered.

Why it lives here:
    These values must stay in lockstep across the two runtimes. Previously each
    config hard-coded its own copies with a comment asking future editors to
    "keep them in step"; defining the defaults once removes that drift risk.

Depended on by:
    - omnifile/config/worker.py     (WorkerConfig defaults)
    - omnifile/config/scheduler.py  (SchedulerConfig defaults)
"""
from __future__ import annotations

# Per-stage budgets in seconds. Safe for local runs; production values are
# supplied at startup and passed into the config objects.
DEFAULT_EXTRACT_TIMEOUT_S: float = 300.0
# Image analysis calls a (possibly remote) VLM, so it is allowed longer than a
# local stage before a stuck job is recovered.
DEFAULT_IMAGE_ANALYSIS_TIMEOUT_S: float = 600.0
DEFAULT_EMBED_TIMEOUT_S: float = 300.0
DEFAULT_STORE_TIMEOUT_S: float = 120.0
