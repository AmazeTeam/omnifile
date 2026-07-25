"""Retrieval Evaluation sub-tab (human-judged) -- rendered inside the Benchmark
page, alongside the existing BEIR Index/Score/Compare tabs.

Different from the BEIR benchmark above it: this one runs the SAME retrieval
the Search page uses over YOUR own indexed corpus, for a curated set of
realistic queries (benchmarks/datasets/<id>/queries.jsonl -- no ground truth).
You label every retrieved text chunk / image Relevant or Not Relevant; labels
persist (benchmarks/judgments/<dataset>.jsonl) and are reused across runs, so
labeling effort compounds instead of repeating. Metrics (Precision@k, Hit
Rate@k, MRR, text/image/hybrid breakdown) are computed from your judgments.

Evaluates retrieval only (parsing -> image VLM -> chunking -> embedding ->
hybrid retrieval -> citations). Never the LLM-generated answer.
"""
from __future__ import annotations

import traceback

import pandas as pd
import streamlit as st

from omnifile.modules.benchmark.domain.entities import Label

from e2e.lib import components as C

_LABEL_CHOICES = [Label.RELEVANT.value, Label.NOT_RELEVANT.value, Label.HIGHLY_RELEVANT.value]
_LABEL_LOOKS = {
    Label.RELEVANT.value: "✅ Relevant",
    Label.NOT_RELEVANT.value: "❌ Not Relevant",
    Label.HIGHLY_RELEVANT.value: "⭐ Highly Relevant",
}


def _reset_run() -> None:
    for key in ("rbench_query", "rbench_run"):
        st.session_state.pop(key, None)


def render(components: dict) -> None:
    st.markdown("### 🧪 Retrieval Evaluation (human-judged)")
    st.caption(
        "Runs the real hybrid search over your indexed corpus for a fixed query set, "
        "then YOU judge each result -- the system never auto-decides correctness. "
        "Judgments persist and are reused on every future run."
    )

    try:
        service = C.get_retrieval_eval_service(components)
    except Exception as exc:  # noqa: BLE001
        st.error("Could not initialise the retrieval-eval service.")
        st.code("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
        return

    datasets = service.list_datasets()
    if not datasets:
        st.warning(
            "No benchmark datasets found under `benchmarks/datasets/`. "
            "Add a `queries.jsonl` there to get started (see benchmarks/README.md)."
        )
        return

    dataset_ids = [d["id"] for d in datasets]
    default_index = dataset_ids.index(service.default_dataset) if service.default_dataset in dataset_ids else 0
    dataset_id = st.selectbox(
        "Dataset", dataset_ids,
        index=default_index,
        format_func=lambda d: f"{d} ({next((x['num_queries'] for x in datasets if x['id']==d), '?')} queries)",
        key="rbench_dataset",
    )

    _render_query_picker(service, dataset_id)
    _render_current_query(service, dataset_id)
    st.divider()
    _render_metrics(service, dataset_id)


# ── query picker ─────────────────────────────────────────────────────────────
def _render_query_picker(service, dataset_id: str) -> None:
    c1, c2 = st.columns([1, 2])
    prefer_unjudged = c1.checkbox("Prefer unjudged queries", value=True)
    if c1.button("🎲 New random query", type="primary"):
        query = service.random_query(dataset_id, prefer_unjudged=prefer_unjudged)
        _reset_run()
        st.session_state.rbench_query = query
        st.rerun()

    queries = {q.id: q for q in service._datasets.load_queries(dataset_id)}  # display picker only
    if queries:
        chosen = c2.selectbox(
            "…or pick a specific query",
            list(queries.keys()),
            format_func=lambda qid: f"{qid} — {queries[qid].query[:70]}",
            index=None,
            placeholder="jump to a specific query id",
            key="rbench_pick",
        )
        if chosen and (st.session_state.get("rbench_query") is None
                       or st.session_state.rbench_query.id != chosen):
            _reset_run()
            st.session_state.rbench_query = queries[chosen]
            st.rerun()


# ── current query + run + judging ───────────────────────────────────────────
def _render_current_query(service, dataset_id: str) -> None:
    query = st.session_state.get("rbench_query")
    if query is None:
        st.info("Click **New random query** to start a labeling session.")
        return

    st.markdown(f"**Query** `{query.id}` · category `{query.category.value}` · tags {', '.join(query.tags) or '—'}")
    st.markdown(f"> {query.query}")

    c1, c2, c3 = st.columns([1, 1, 2])
    strategy = c1.selectbox("Strategy", ["hybrid", "dense", "sparse"], index=0)
    top_k = c2.number_input("top_k", 1, 50, 10)
    if c3.button("▶️ Run retrieval", type="primary"):
        with st.spinner("Retrieving…"):
            try:
                run = service.run_query(dataset_id, query.id, top_k=int(top_k), strategy=strategy)
                st.session_state.rbench_run = run
            except Exception as exc:  # noqa: BLE001
                st.error("Retrieval failed.")
                st.code("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
                return

    run = st.session_state.get("rbench_run")
    if run is not None:
        _render_results(service, dataset_id, query.id, run)


def _render_results(service, dataset_id: str, query_id: str, run) -> None:
    if not run.results:
        st.warning("No results retrieved for this query.")
        return

    existing_labels = service.judgments_for_query(dataset_id, query_id)
    st.markdown(f"#### Results ({len(run.results)}) — strategy `{run.strategy}`, top_k `{run.top_k}`")

    for item in run.results:
        is_image = item.source_kind == "image"
        badge = "🖼 image" if is_image else "📄 text"
        citation = " · ".join(
            filter(None, [
                item.path,
                f"p.{item.page_number}" if item.page_number is not None else None,
                item.section_title,
            ])
        )
        with st.container(border=True):
            top = st.columns([0.6, 3, 1.4])
            top[0].markdown(f"**#{item.rank}**")
            top[1].markdown(f"{badge} · score `{item.score:.3f}` · sources `{', '.join(item.sources)}`")
            top[1].caption(citation or "(no citation resolved)")

            if is_image:
                thumb = _thumbnail_for(service, item)
                if thumb:
                    try:
                        st.image(thumb, width=240, caption="VLM caption/OCR below")
                    except Exception:  # noqa: BLE001
                        st.caption("(image file unavailable)")
                st.caption(item.text or "(no VLM text)")
            else:
                st.markdown(f"> {item.text[:600]}{'…' if len(item.text) > 600 else ''}")

            current_label = existing_labels.get(item.vector_id)
            choice = top[2].radio(
                "Judge", _LABEL_CHOICES, index=_LABEL_CHOICES.index(current_label) if current_label in _LABEL_CHOICES else None,
                format_func=lambda v: _LABEL_LOOKS[v],
                key=f"judge-{query_id}-{item.vector_id}",
                label_visibility="collapsed",
            )
            if choice and choice != current_label:
                service.judge(dataset_id, query_id, item.vector_id, choice)
                existing_labels[item.vector_id] = choice
                st.toast(f"Saved: {_LABEL_LOOKS[choice]} for rank #{item.rank}")


def _thumbnail_for(service, item) -> str | None:
    """Resolve a retrieved image chunk to a viewable file path, the same way
    the Images view does (extracted_images scratch path, or the original file
    for a standalone image) -- via a direct DB read scoped to this job/index."""
    try:
        import psycopg
        from psycopg.rows import dict_row

        db_url = service._runner._metadata_db.database_url  # PostgresMetadataDB
        with psycopg.connect(db_url, row_factory=dict_row) as conn:
            row = conn.execute(
                "SELECT image_path FROM extracted_images WHERE job_id = %s AND image_index = %s",
                (item.job_id, item.image_index),
            ).fetchone()
            if row and row["image_path"]:
                return row["image_path"]
            if item.path:
                return item.path
    except Exception:  # noqa: BLE001
        return item.path
    return None


# ── metrics ──────────────────────────────────────────────────────────────────
def _render_metrics(service, dataset_id: str) -> None:
    st.markdown("#### 📈 Metrics")
    if st.button("Recompute metrics from judgments"):
        st.session_state.rbench_metrics = service.metrics(dataset_id)

    metrics = st.session_state.get("rbench_metrics") or service.metrics(dataset_id)
    st.session_state.rbench_metrics = metrics

    coverage = metrics["coverage"]
    st.caption(
        f"{coverage['judged_queries']}/{coverage['total_queries']} queries have at least one "
        f"judged result ({coverage['unjudged_queries']} not yet judged)."
    )

    overall = metrics["overall"]
    m1, m2, m3 = st.columns(3)
    m1.metric("Overall score (mean MRR)", f"{overall['score']:.3f}")
    m2.metric("Avg MRR", f"{overall['mrr']:.3f}")
    m3.metric("Judged queries", overall["num_queries"])

    st.markdown("**Overall — Precision@k / Hit Rate@k**")
    st.dataframe(_metric_table(overall), use_container_width=True)

    st.markdown("**Breakdown by category**")
    tabs = st.tabs(["text", "image", "hybrid"])
    for tab, bucket in zip(tabs, ("text", "image", "hybrid")):
        with tab:
            block = metrics["breakdown"].get(bucket, {})
            if not block or block.get("num_queries", 0) == 0:
                st.caption("No judged queries in this category yet.")
                continue
            st.caption(f"{block['num_queries']} judged queries · MRR {block['mrr']:.3f}")
            st.dataframe(_metric_table(block), use_container_width=True)

    st.divider()
    c1, c2 = st.columns(2)
    if c1.button("⬇️ Export JSON"):
        path = service.export(dataset_id, "json")
        st.success(f"Exported to `{path}`")
    if c2.button("⬇️ Export CSV"):
        path = service.export(dataset_id, "csv")
        st.success(f"Exported to `{path}`")


def _metric_table(block: dict) -> pd.DataFrame:
    ks = sorted(block["precision_at_k"].keys(), key=int)
    return pd.DataFrame(
        {
            "k": ks,
            "Precision@k": [round(block["precision_at_k"][k], 4) for k in ks],
            "Hit Rate@k": [round(block["hit_rate_at_k"][k], 4) for k in ks],
        }
    ).set_index("k")
