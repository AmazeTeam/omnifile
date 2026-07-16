"""
Scheduler runtime entry point (housekeeping loop).

Purpose:
    The runnable maintenance process. Builds a HousekeepingWorker and invokes its
    ``sweep`` on a fixed interval.

Where it fits in the pipeline:
    A separate runtime from the workers; keeps the indexing environment healthy.

Depends on:
    - apps/scheduler/config.py       (SchedulerConfig)
    - apps/scheduler/housekeeping.py (HousekeepingWorker)
    - the concrete JobsBuffer + artifact buffers (constructed here).

Called by:
    - the OS / process manager (python -m omnifile.apps.scheduler.main).
"""
from __future__ import annotations

import logging
import time


def build_housekeeper(config, db_path: str):
    """Construct a HousekeepingWorker over the shared buffers at ``db_path``."""
    from omnifile.apps.scheduler.housekeeping import HousekeepingWorker
    from omnifile.modules.buffer.infrastructure.buffer import (
        ChunksBuffer,
        JobsBuffer,
        MetadataBuffer,
        VectorBuffer,
    )

    jobs = JobsBuffer(db_path)
    metadata_buffer = MetadataBuffer(db_path)
    chunks_buffer = ChunksBuffer(db_path)
    vector_buffer = VectorBuffer(db_path)
    return HousekeepingWorker(
        jobs, metadata_buffer, chunks_buffer, vector_buffer, config
    )


def main() -> None:
    """
    Scheduler entry point: load SchedulerConfig, construct the buffers, build a
    HousekeepingWorker, and call ``sweep()`` on a fixed interval.

    Usage: ``python -m omnifile.apps.scheduler.main [buffers_db_path]``
    Called by: the process manager.
    """
    import sys

    from omnifile.apps.scheduler.config import SchedulerConfig
    from omnifile.apps.worker.config import WorkerConfig

    logging.basicConfig(level=logging.INFO)

    # Default to the same buffers file the worker runtime uses.
    db_path = sys.argv[1] if len(sys.argv) > 1 else WorkerConfig().buffers_db_path
    config = SchedulerConfig()
    housekeeper = build_housekeeper(config, db_path)

    logging.getLogger(__name__).info(
        "Scheduler started (sweep every %ss, buffers=%s)",
        config.sweep_interval_seconds,
        db_path,
    )
    while True:
        housekeeper.sweep()
        time.sleep(config.sweep_interval_seconds)


if __name__ == "__main__":
    main()
