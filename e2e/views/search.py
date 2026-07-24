"""Search view — index a folder into the PRODUCT store and query it (hybrid)."""
from __future__ import annotations

import time
import traceback
from pathlib import Path

import streamlit as st

from omnifile.modules.shared.schemas import Query, SearchStrategy

from e2e.lib import components as C
from e2e.lib import runstate
from e2e.lib.indexing import run_folder_index
from e2e.lib.logbuf import log
from e2e.lib.osutil import browse_folder, document_path, open_path
from e2e.lib.styling import kind_badge, metric_card, mode_pill


def _render_resume_status(components: dict) -> None:
    """Show unfinished job counts left from a previous run, if any.

    Job state lives in PostgreSQL, so it survives a closed tab or a restarted
    server; a job caught mid-stage is reclaimed to 'queued_*' automatically
    the next time you click Index (see TextIndexingEngine.start()). This
    panel is what lets you actually *see* that state rather than trust it.
    """
    try:
        counts = components["jobs"].status_counts()
    except Exception:  # noqa: BLE001 - DB hiccup; the rest of the page still works
        return
    pending = {status: n for status, n in counts.items() if status != "done"}
    if not pending:
        return
    in_flight = sum(n for status, n in pending.items() if status.endswith("ing"))
    queued = sum(n for status, n in pending.items() if status.startswith("queued_"))
    failed = pending.get("failed", 0)
    bits = []
    if queued:
        bits.append(f"{queued} queued")
    if in_flight:
        bits.append(f"{in_flight} mid-stage from a previous run")
    if failed:
        bits.append(f"{failed} failed")
    st.info(
        f"⏸ Unfinished work found: {', '.join(bits)}. Click **Index** below (same folder) "
        "to pick up exactly where you left off."
    )


def render(components: dict) -> None:
    st.markdown("## 📥 Index a folder")

    if not runstate.is_indexing():
        _render_resume_status(components)

    with st.expander("Indexing options", expanded=False):
        c1, c2, c3, c4 = st.columns(4)
        extract_w = c1.number_input("Extract workers", 1, 16, 2)
        image_w = c2.number_input("Image (VLM) workers", 1, 16, 2,
                                  help="Concurrent VLM calls for image analysis.")
        embed_w = c3.number_input("Embed workers", 1, 16, 4)
        store_w = c4.number_input("Store workers", 1, 16, 1)

    col_path, col_browse, col_btn = st.columns([4, 1, 1])
    folder_input = col_path.text_input(
        "Folder Path",
        value=st.session_state.get("folder", ""),
        placeholder=r"D:\Desktop\omnifile\demo_docs",
        help="Absolute path to a folder of documents on this machine.",
    )
    col_browse.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
    if col_browse.button("📂 Browse…", use_container_width=True, disabled=runstate.is_indexing()):
        selected = browse_folder(st.session_state.get("folder") or None)
        if selected:
            st.session_state.folder = selected
            st.rerun()
    col_btn.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
    start = col_btn.button("🚀 Index", type="primary", use_container_width=True,
                           disabled=runstate.is_indexing())

    if runstate.is_indexing():
        st.info(f"An index is currently running: {runstate.current()}. Please wait.")

    if start:
        st.session_state.folder = folder_input
        folder = Path(folder_input.strip().strip('"'))
        if not folder_input.strip():
            st.warning("Enter a folder path first.")
        elif not folder.exists() or not folder.is_dir():
            st.error(f"Folder not found: {folder}")
        else:
            st.caption("⚠️ Keep this tab open — closing it interrupts the run.")
            try:
                with runstate.indexing(f"folder {folder.name}"):
                    with st.spinner("Running the indexing pipeline…"):
                        summary = run_folder_index(
                            components, folder,
                            extract_workers=int(extract_w),
                            image_workers=int(image_w),
                            embed_workers=int(embed_w),
                            store_workers=int(store_w),
                        )
                st.session_state.index_summary = summary
                C.reset_search_service()  # rebuild BM25 corpus with the new chunks
                st.session_state.results = None
            except RuntimeError as exc:  # index-in-progress guard
                st.warning(str(exc))
            except Exception as exc:  # noqa: BLE001
                st.error("❌ Indexing failed.")
                st.code("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
                log(f"Indexing FAILED: {exc}")

    summary = st.session_state.get("index_summary")
    if summary:
        if summary.get("enqueued", 0) == 0:
            st.info(
                "ℹ️ No new or changed files found — everything in this folder is already "
                "indexed (OmniFile deduplicates by file content, so re-indexing an unchanged "
                "folder is a safe no-op)."
            )
        elif summary["failed"]:
            st.warning(f"⚠️ Completed with {summary['failed']} failed document(s).")
        else:
            st.success("✅ Indexing completed")
        cards = [
            ("Documents", summary["documents"]),
            ("Chunks +", summary["chunks_delta"]),
            ("Vectors", summary["vectors_total"]),
            ("Elapsed", f"{summary['elapsed']:.2f}s"),
        ]
        for col, (label, value) in zip(st.columns(4), cards):
            col.markdown(metric_card(label, value), unsafe_allow_html=True)

    st.divider()

    # ── Search ────────────────────────────────────────────────────────────
    st.markdown("## 🔍 Search")
    stats = C.index_stats(components)

    col_q, col_opt = st.columns([3, 1])
    query_text = col_q.text_input("Search query", placeholder="What is machine learning?")
    strategy = col_opt.selectbox("Strategy", ["hybrid", "dense", "sparse"],
                                 index=["hybrid", "dense", "sparse"].index(
                                     st.session_state.get("default_strategy", "hybrid")))
    top_k = st.slider("Results (top_k)", 1, 25, st.session_state.get("default_top_k", 5))
    do_search = st.button("🔎 Search", type="primary")

    if do_search:
        if not query_text.strip():
            st.warning("Enter a search query first.")
        elif stats["chunks"] == 0:
            st.info("No indexed documents yet — index a folder above first.")
        else:
            try:
                service = C.get_search_service(components)
                started = time.perf_counter()
                results = service.search(
                    Query(text=query_text, top_k=top_k, strategy=SearchStrategy(strategy))
                )
                st.session_state.search_time = time.perf_counter() - started
                st.session_state.results = results
                log(f"Search ({strategy}) {query_text!r} -> {len(results)} in "
                    f"{st.session_state.search_time:.3f}s")
            except Exception as exc:  # noqa: BLE001
                st.error("❌ Search failed.")
                st.code("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))

    if st.session_state.get("notice"):
        kind, message = st.session_state.notice
        getattr(st, kind)(message)
        st.session_state.notice = None

    results = st.session_state.get("results")
    if results is not None:
        if not results:
            st.info("No relevant results found.")
        else:
            st.markdown(f"**{len(results)} result(s)** · {st.session_state.get('search_time', 0):.3f}s")
            for position, result in enumerate(results):
                path = document_path(components, result.job_id)
                name = path.name if path else f"job {result.job_id[:8]}"
                is_image = result.source_kind == "image"
                icon = "🖼" if is_image else "📄"
                with st.expander(f"#{result.rank} · {icon} {name} · score {result.score:.4f}",
                                 expanded=(position == 0)):
                    st.markdown(
                        f'<div class="of-card">{mode_pill(result.sources)}'
                        f'{kind_badge(result.source_kind)}'
                        f'<span style="color:#6b7a90;font-size:.82rem">chunk #{result.chunk_index} '
                        f'· score {result.score:.6f}</span></div>',
                        unsafe_allow_html=True,
                    )
                    # For an image hit, show the actual image beside its VLM text.
                    if is_image:
                        thumb = C.thumbnail_path(components, result.job_id, result.image_index)
                        if thumb and Path(thumb).exists():
                            img_col, txt_col = st.columns([1, 2])
                            img_col.image(thumb, use_container_width=True)
                            txt_col.write(result.text)
                        else:
                            st.write(result.text)
                            st.caption("(image file no longer on disk — showing VLM text only)")
                    else:
                        st.write(result.text)

                    bits = []
                    if is_image:
                        bits.append(f"image #{result.image_index}")
                    if result.page_number is not None:
                        bits.append(f"page {result.page_number}")
                    if result.section_title and not is_image:
                        bits.append(f"section “{result.section_title}”")
                    if bits:
                        st.caption("Provenance: " + " · ".join(bits))
                    st.markdown(f'<div class="of-path">{icon} {path or "path unavailable"}</div>',
                                unsafe_allow_html=True)
                    if path and st.button("📂 Open source file", key=f"open-{position}"):
                        ok, message = open_path(path)
                        st.session_state.notice = ("success" if ok else "warning", message)
                        st.rerun()

    # ── Browse chunks ─────────────────────────────────────────────────────
    with st.expander("📄 Browse indexed chunks"):
        st.caption("The raw searchable units. Text chunks come from documents; "
                   "image chunks are the VLM's caption + transcription of an image.")
        bc1, bc2 = st.columns([1, 1])
        kind_choice = bc1.selectbox("Show", ["all", "text only", "image only"], key="chunk_kind")
        limit = bc2.slider("Max chunks", 5, 200, 30, key="chunk_limit")
        kind = {"text only": "text", "image only": "image"}.get(kind_choice)
        if stats["chunks"] == 0:
            st.info("No chunks yet — index a folder first.")
        else:
            for row in C.browse_chunks(components, kind=kind, limit=limit):
                where = ""
                if row["source_kind"] == "image":
                    where = f" · image #{row['image_index']}"
                    if row["page_number"] is not None:
                        where += f" · page {row['page_number']}"
                st.markdown(
                    f'{kind_badge(row["source_kind"])}'
                    f'<span style="color:#6b7a90;font-size:.8rem">'
                    f'vector_id {row["vector_id"]}{where}</span>',
                    unsafe_allow_html=True,
                )
                preview = row["text"][:400] + ("…" if len(row["text"]) > 400 else "")
                # For an image chunk, show the image itself next to its VLM text.
                if row["source_kind"] == "image":
                    thumb = C.thumbnail_path(components, row["job_id"], row["image_index"])
                    if thumb and Path(thumb).exists():
                        img_col, txt_col = st.columns([1, 2])
                        img_col.image(thumb, use_container_width=True)
                        txt_col.write(preview)
                    else:
                        st.write(preview)
                        st.caption("(image file not on disk — VLM text only)")
                else:
                    st.write(preview)
                st.divider()

    # ── Index management ──────────────────────────────────────────────────
    with st.expander("🧹 Index management (danger zone)"):
        st.caption("Wipe the PRODUCT store (folder index) and start fresh.")
        if st.button("Clear main index", disabled=runstate.is_indexing()):
            C.clear_main_index(components)
            st.session_state.index_summary = None
            st.session_state.results = None
            st.success("Main index cleared.")
            st.rerun()
