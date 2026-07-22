"""Folder indexing with inline (blocking) progress — lifted from the original
run_indexing. Polls the engine on the main run and updates the UI live; the tab
must stay open for the duration."""
from __future__ import annotations

import time
from pathlib import Path

import streamlit as st

from omnifile.modules.text_indexing.application.factory import build_text_indexing_engine

from e2e.lib import components as C
from e2e.lib.logbuf import log
from e2e.lib.styling import ICONS, STAGES, stage_state


def run_folder_index(
    components: dict,
    folder: Path,
    *,
    extract_workers: int = 2,
    embed_workers: int = 4,
    store_workers: int = 1,
) -> dict:
    """Index a folder into the PRODUCT store with a live progress bar."""
    from omnifile.config.worker import WorkerConfig

    base = components["config"]
    config = WorkerConfig(
        buffers_db_path=base.buffers_db_path,
        faiss_index_dir=base.faiss_index_dir,
        metadata_database_url=base.metadata_database_url,
        embedding_model_name=base.embedding_model_name,
        extract_workers=extract_workers,
        embed_workers=embed_workers,
        store_workers=store_workers,
    )
    engine = build_text_indexing_engine(
        config,
        embedder=components["embedder"],
        metadata_db=components["metadata_db"],
        chunk_store=components["chunk_store"],
        vector_store=components["vector_store"],
    )

    before = C.index_stats(components)
    progress = st.progress(0.0, text="Starting pipeline…")
    stage_box = st.empty()
    started = time.perf_counter()

    log(f"Indexing started: {folder}")
    engine.start(folder, recursive=True)
    try:
        while True:
            status = engine.status()
            states = stage_state(status)
            counts = status.get("counts", {})
            enqueued = status.get("enqueued", 0)
            finished = counts.get("done", 0) + counts.get("failed", 0)

            rows = "".join(
                f'<div class="of-stage">{ICONS[states[name]]} <b>{name}</b>'
                f'<span style="color:#6b7a90;font-size:.85rem"> — {desc}</span></div>'
                for name, desc in STAGES
            )
            stage_box.markdown(f'<div class="of-card">{rows}</div>', unsafe_allow_html=True)

            fraction = (finished / enqueued) if enqueued else 0.0
            dps = finished / (time.perf_counter() - started) if finished else 0.0
            progress.progress(
                min(fraction, 1.0),
                text=f"Processed {finished}/{enqueued or '?'} documents… ({dps:.1f}/s)",
            )
            if status.get("discovery_done") and not status.get("active"):
                break
            time.sleep(0.35)
    finally:
        engine.stop()

    elapsed = time.perf_counter() - started
    final = engine.status()
    after = C.index_stats(components)
    progress.progress(1.0, text="Pipeline drained")
    stage_box.markdown(
        '<div class="of-card">'
        + "".join(
            f'<div class="of-stage">✅ <b>{name}</b>'
            f'<span style="color:#6b7a90;font-size:.85rem"> — {desc}</span></div>'
            for name, desc in STAGES
        )
        + "</div>",
        unsafe_allow_html=True,
    )

    # "documents"/"failed" are derived from the PERMANENT chunk store (a delta,
    # like chunks_delta below), not from the transient jobs table's live status
    # counts -- those can be pruned by housekeeping between a worker marking a
    # job "done" and this final read, which would otherwise make a fully
    # successful run report 0 documents despite real chunks/vectors landing.
    documents_succeeded = after["documents"] - before["documents"]
    result = {
        "documents": documents_succeeded,
        "failed": max(0, final.get("enqueued", 0) - documents_succeeded),
        "chunks_delta": after["chunks"] - before["chunks"],
        "vectors_total": after["vectors"],
        "elapsed": elapsed,
        # Distinguishes "0 documents because nothing was new" from a silent
        # failure: discovery dedupes by content hash against the permanent
        # store, so re-indexing an unchanged folder legitimately enqueues 0.
        "enqueued": final.get("enqueued", 0),
    }
    log(f"Indexing finished in {elapsed:.2f}s — {result['documents']} done, "
        f"{result['failed']} failed, +{result['chunks_delta']} chunks")
    return result
