"""Shared in-page log buffer.

Pipeline work runs on the engine's own worker threads, which cannot touch
`st.*` / `st.session_state`; they emit standard logging records instead, which
this module collects into a module-level ring buffer the UI can render.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque

import streamlit as st

_LOG_BUFFER: deque[str] = deque(maxlen=500)
_LOG_LOCK = threading.Lock()


class _BufferHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = (f"{time.strftime('%H:%M:%S')}  {record.levelname:<7} "
                    f"{record.name.split('.')[-1]}: {record.getMessage()}")
        except Exception:  # noqa: BLE001 - a broken log line must never break the UI
            return
        with _LOG_LOCK:
            _LOG_BUFFER.append(line)


@st.cache_resource
def install_log_handler() -> bool:
    handler = _BufferHandler()
    handler.setLevel(logging.INFO)
    root = logging.getLogger("omnifile")
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    return True


def log(message: str) -> None:
    with _LOG_LOCK:
        _LOG_BUFFER.append(f"{time.strftime('%H:%M:%S')}  UI      ui: {message}")


def logs() -> list[str]:
    with _LOG_LOCK:
        return list(_LOG_BUFFER)


def clear() -> None:
    with _LOG_LOCK:
        _LOG_BUFFER.clear()
