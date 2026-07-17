"""
Scheduler runtime entry point (thin housekeeping loop).

Purpose:
    The runnable maintenance process. It only loads configuration, asks the
    text_indexing module to build a HousekeepingWorker, and invokes ``sweep`` on a
    fixed interval. The maintenance/recovery logic itself lives in the module
    (text_indexing.application.housekeeping), alongside the pipeline and the
    worker orchestrator, per docs/indexing/engine.

Called by:
    - the OS / process manager (python -m omnifile.apps.scheduler.main).
"""
from __future__ import annotations

import logging
import time


def main() -> None:
    """
    Scheduler entry point: load SchedulerConfig, build a HousekeepingWorker via the
    text_indexing module, and call ``sweep()`` on a fixed interval.

    Usage: ``python -m omnifile.apps.scheduler.main [buffers_db_path]``
    """
    import sys

    from omnifile.config.env import load_local_env
    from omnifile.config.scheduler import SchedulerConfig
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.text_indexing.application.factory import build_housekeeper

    logging.basicConfig(level=logging.INFO)

    # Pull secrets from the repo-root .env before reading configuration.
    load_local_env()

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
