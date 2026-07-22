"""Cross-session 'an index is running' guard.

Module-level (shared across all Streamlit sessions in the process) so two browser
tabs cannot start indexers at once -- two concurrent runs over the same store race
on discovery/dedup and on the per-run buffer reset (see benchmark/service.py's
index_dataset), corrupting each other's progress counts and job state.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager

_LOCK = threading.Lock()
_INDEXING = {"active": False, "what": ""}


def is_indexing() -> bool:
    with _LOCK:
        return _INDEXING["active"]


def current() -> str:
    with _LOCK:
        return _INDEXING["what"]


@contextmanager
def indexing(what: str):
    with _LOCK:
        if _INDEXING["active"]:
            raise RuntimeError(f"An index is already running: {_INDEXING['what']}")
        _INDEXING.update(active=True, what=what)
    try:
        yield
    finally:
        with _LOCK:
            _INDEXING.update(active=False, what="")
