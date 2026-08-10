"""Ask view — LLM answers grounded in the PRODUCT store (the folder you indexed).

Never uses benchmark data. Shows the answer, its citations, and the retrieved
passages that fed it (transparency), plus token usage and a small history.
"""
from __future__ import annotations

import html
from pathlib import Path

import streamlit as st

from omnifile.modules.shared.schemas import Query, SearchStrategy

from e2e.lib import components as C
from e2e.lib import runstate
from e2e.lib.evalpanel import render_evaluation
from e2e.lib.osutil import document_path, open_path
from e2e.lib.styling import kind_badge, mode_pill


def _render_sources(components: dict, citations: list) -> None:
    if not citations:
        st.caption("No sources cited (the model answered without markers, or found nothing to cite).")
        return
    st.markdown("**Sources**")
    for cite in citations:
        loc = []
        if cite.source_kind == "image":
            loc.append(f"image #{cite.image_index}")
        if cite.page_number is not None:
            loc.append(f"p.{cite.page_number}")
        if cite.section_title and cite.source_kind != "image":
            loc.append(cite.section_title)
        suffix = f" · {' · '.join(loc)}" if loc else ""
        badge = "🖼 " if cite.source_kind == "image" else ""
        st.markdown(
            f'<div class="of-cite">[{cite.marker}] {badge}'
            f'{html.escape(cite.path or cite.job_id)}{suffix}</div>',
            unsafe_allow_html=True,
        )


def _render_passages(components: dict, results: list) -> None:
    with st.expander(f"🔎 Retrieved passages ({len(results)}) — what the answer is based on"):
        for position, r in enumerate(results):
            path = document_path(components, r.job_id)
            st.markdown(
                f'<div class="of-card">{mode_pill(r.sources)}{kind_badge(r.source_kind)}'
                f'<span style="color:#6b7a90;font-size:.82rem">[{r.rank}] score {r.score:.4f}</span>'
                f'</div>', unsafe_allow_html=True)
            shown_as_image = False
            if r.source_kind == "image":
                thumb = C.thumbnail_path(components, r.job_id, r.image_index)
                if thumb and Path(thumb).exists():
                    cols = st.columns([1, 2])
                    cols[0].image(thumb, use_container_width=True)
                    cols[1].write(r.text)
                    shown_as_image = True
            if not shown_as_image:
                st.write(r.text)
            st.markdown(f'<div class="of-path">📄 {path or "path unavailable"}</div>',
                        unsafe_allow_html=True)
            if path and st.button("📂 Open file", key=f"ask-open-{position}"):
                ok, message = open_path(path)
                st.session_state.notice = ("success" if ok else "warning", message)
                st.rerun()


def render(components: dict) -> None:
    st.markdown("## 💬 Ask")
    st.caption("Answers are grounded **only** in your indexed folder — not benchmark data.")

    stats = C.index_stats(components)
    if stats["chunks"] == 0:
        st.info("No documents indexed yet. Go to **Search** and index a folder first.")
        return

    status = C.llm_status()
    if not status["key_ok"]:
        st.error("No LLM key configured. Set GROQ_API_KEYS in .env (see **Settings**).")
        return

    question = st.text_input("Your question", placeholder="What does the architecture doc say about storage?")
    c1, c2, c3 = st.columns([1, 1, 1])
    top_k = c1.slider("Passages (top_k)", 1, 15, st.session_state.get("default_top_k", 5))
    stream_on = c2.checkbox("Stream", value=True, help="Stream tokens live (token counts only shown when off).")
    ask = c3.button("💬 Ask", type="primary", use_container_width=True,
                    disabled=runstate.is_indexing())

    just_answered = False
    if ask and question.strip():
        service = C.get_answer_service(components)
        # Retrieve first so we can show the passages and short-circuit on no context.
        search = C.get_search_service(components)
        results = search.search(Query(text=question, top_k=top_k, strategy=SearchStrategy.HYBRID))
        if not results:
            st.warning("I don't know based on the indexed documents (nothing relevant was retrieved).")
            st.session_state.ask_answer = None
            st.session_state.ask_results = None
        else:
            try:
                st.markdown("### Answer")
                if stream_on:
                    streamed = service.stream(question, top_k=top_k)
                    st.write_stream(delta.text for delta in streamed)
                    answer = streamed.answer
                else:
                    with st.spinner("Thinking…"):
                        answer = service.answer(question, top_k=top_k)
                    st.write(answer.text)
            except Exception as exc:  # noqa: BLE001 - surface API/LLM errors cleanly
                st.error(f"LLM request failed: {type(exc).__name__}: {exc}")
                st.session_state.ask_answer = None
                st.session_state.ask_results = None
            else:
                st.session_state.ask_answer = answer
                st.session_state.ask_results = results
                just_answered = True

                # Prepend to the in-session history.
                history = st.session_state.setdefault("ask_history", [])
                history.insert(0, {"q": question, "text": answer.text,
                                   "citations": len(answer.citations)})
                del history[8:]

    # Persisted render: an "Open file" click inside _render_passages triggers
    # its own rerun, on which `ask` is no longer True -- without persisting to
    # session_state, the just-shown answer would vanish the moment you tried
    # to open one of its sources.
    answer = st.session_state.get("ask_answer")
    results = st.session_state.get("ask_results")
    if answer is not None:
        if not just_answered:
            st.markdown("### Answer")
            st.write(answer.text)
        _render_sources(components, answer.citations)
        if answer.prompt_tokens is not None:
            st.caption(f"Tokens — prompt {answer.prompt_tokens}, "
                       f"completion {answer.completion_tokens} · finish: {answer.finish_reason}")
        _render_passages(components, results)

        # Automatically evaluate the freshly generated answer (RAGAS). Gated on
        # just_answered so reruns (e.g. an open-file click) don't re-score.
        if just_answered:
            render_evaluation(question, answer.text, [r.text for r in results])

    if st.session_state.get("notice"):
        kind, message = st.session_state.notice
        getattr(st, kind)(message)
        st.session_state.notice = None

    history = st.session_state.get("ask_history", [])
    if history:
        st.divider()
        st.markdown("### Recent")
        for item in history:
            with st.expander(f"❓ {item['q'][:80]}"):
                st.write(item["text"])
                st.caption(f"{item['citations']} citation(s)")
