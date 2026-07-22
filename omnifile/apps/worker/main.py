"""
Worker runtime entry point (thin).

Purpose:
    The runnable worker process. It does NOT know how the pipeline is wired --
    that logic lives in the text_indexing module. This entry point only loads
    configuration, asks the module to build a fully wired engine, and drives one
    indexing run over the target folder.

Where it fits:
    apps depend on the text_indexing engine through its public API
    (build_text_indexing_engine + ITextIndexingEngine). All pipeline connection
    logic and the concurrency model live inside the module.

Called by:
    - the OS / process manager (this module is the worker runtime entry point).
    - later: the API layer may build the engine and drive start()/status()/stop()
      directly for non-blocking, monitorable runs.
"""
from __future__ import annotations

import logging


def main() -> None:
    """
    Worker-runtime entry point.

    Usage: ``python -m omnifile.apps.worker.main <folder-to-index> [--no-recursive]``

    Loads WorkerConfig, asks the text_indexing module to build the engine, and
    runs one indexing pass over the target folder (blocking until it drains).
    """
    import sys
    from pathlib import Path

    from omnifile.config.env import load_local_env
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.text_indexing.application.factory import (
        build_text_indexing_engine,
    )

    logging.basicConfig(level=logging.INFO)

    # Pull METADATA_DATABASE_URL (and any other secrets) from the repo-root .env
    # before WorkerConfig reads the environment.
    load_local_env()

    args = list(sys.argv[1:])
    recursive = "--no-recursive" not in args
    positional = [a for a in args if not a.startswith("--")]
    if not positional:
        raise SystemExit(
            "usage: python -m omnifile.apps.worker.main <folder> [--no-recursive]"
        )
    target = Path(positional[0])

    config = WorkerConfig()
    engine = build_text_indexing_engine(config)
    final = engine.run_blocking(target, recursive=recursive)
    logging.getLogger(__name__).info("Indexing run finished: %s", final["counts"])


if __name__ == "__main__":
    main()
