"""Benchmark view — BEIR index/score/results. Evaluation-only; never the LLM.

Reuses the same PostgreSQL/pgvector pipeline but against isolated per-dataset stores
(`omnifile_beir_<x>` + data/beir/<x>/). Shares the product embedder (same model).
"""
from __future__ import annotations

import os

import pandas as pd
import streamlit as st

from omnifile.modules.benchmark import service

from e2e.lib import components as C
from e2e.lib import runstate
from e2e.views import retrieval_eval


def _base_url() -> str | None:
    return os.environ.get("METADATA_DATABASE_URL")


def _metrics_dataframe(reports: dict, top_k: int) -> pd.DataFrame:
    """{strategy: {metric: value}} -> a DataFrame with labeled columns, in
    service.METRICS' fixed order, so every table/download in this view shows
    the same metric set consistently."""
    cols = {key: (f"nDCG@{top_k}" if key == "ndcg" else meta["label"])
            for key, meta in service.METRICS.items()}
    return pd.DataFrame({
        strat: {cols[key]: r.get(key, 0.0) for key in service.METRICS if key in r}
        for strat, r in reports.items()
    }).T


def render(components: dict) -> None:
    st.markdown("## 📊 Benchmark (BEIR)")
    st.caption("Evaluation only — this is **separate** from your folder index; the Ask page never uses it.")

    base_url = _base_url()
    if not base_url:
        st.error("METADATA_DATABASE_URL is not set (see .env). The benchmark derives its own "
                 "per-dataset databases from it.")
        return
    embedder = components["embedder"]

    # ── Dataset status table ──────────────────────────────────────────────
    rows = service.list_datasets()
    st.dataframe(
        pd.DataFrame([{
            "dataset": r["name"], "~docs": r["docs"],
            "indexed": "✅" if r["indexed"] else "—",
            # Keep object columns single-typed (all str) or Arrow/st.dataframe errors.
            "indexed_docs": str(r["n_docs"]) if r["n_docs"] else "—",
            "embedding_model": r["embedding_model"] or "—",
            "indexed_at": r["indexed_at"] or "—",
            "note": r["note"],
        } for r in rows]),
        hide_index=True, use_container_width=True,
    )

    indexed_names = [r["name"] for r in rows if r["indexed"]]

    tab_index, tab_score, tab_compare, tab_eval, tab_batch = st.tabs(
        ["① Index", "② Score", "③ Compare", "④ Retrieval Eval", "⑤ Batch"]
    )

    # ── Index ─────────────────────────────────────────────────────────────
    with tab_index:
        names = [r["name"] for r in rows]
        dataset = st.selectbox("Dataset", names + ["custom…"])
        if dataset == "custom…":
            dataset = st.text_input("BEIR dataset name", value="scifact")

        c1, c2, c3, c4 = st.columns(4)
        docs = c1.number_input("Docs (0 = full corpus)", 0, 200000, 0, 100)
        ex_w = c2.number_input("Extract workers", 1, 16, 2)
        em_w = c3.number_input("Embed workers", 1, 16, 8)
        st_w = c4.number_input("Store workers", 1, 16, 1)

        already = service.is_indexed(dataset)
        force = st.checkbox("Re-index (overwrite existing)", value=False) if already else False
        eta = service.estimated_minutes(dataset, int(em_w))
        if not docs and eta:
            st.caption(f"Estimated full-corpus index time: ~{eta:.0f} min. First index downloads "
                       "the dataset from HuggingFace. Keep this tab open.")
        if already and not force:
            st.info(f"'{dataset}' is already indexed — Score it in the next tab, or tick "
                    "Re-index to rebuild.")

        if st.button("🏗️ Index dataset", type="primary", disabled=runstate.is_indexing()):
            progress = st.progress(0.0, text="Starting…")

            def _cb(done, total, dps):
                frac = (done / total) if total else 0.0
                progress.progress(min(frac, 1.0), text=f"{done}/{total} docs · {dps:.1f}/s")

            try:
                with runstate.indexing(f"BEIR {dataset}"):
                    with st.spinner(f"Indexing {dataset}…"):
                        manifest = service.index_dataset(
                            dataset, base_url=base_url, embedder=embedder,
                            docs=int(docs), force=force or not already,
                            extract_workers=int(ex_w), embed_workers=int(em_w),
                            store_workers=int(st_w), progress_cb=_cb,
                        )
                progress.progress(1.0, text="Done")
                st.success(f"Indexed {manifest['n_docs']} docs in "
                           f"{manifest['elapsed_seconds']:.1f}s "
                           f"({manifest['docs_per_sec']:.2f}/s).")
                st.rerun()
            except service.IndexExistsError as exc:
                st.warning(f"{exc} Tick 'Re-index' to overwrite.")
            except RuntimeError as exc:
                st.warning(str(exc))
            except Exception as exc:  # noqa: BLE001
                st.error(f"Indexing failed: {type(exc).__name__}: {exc}")

    # ── Score ─────────────────────────────────────────────────────────────
    with tab_score:
        if not indexed_names:
            st.info("Nothing indexed yet. Index a dataset in the first tab.")
        else:
            chosen = st.multiselect("Datasets to score (combined shows the mean)",
                                    indexed_names, default=indexed_names[:1])
            c1, c2 = st.columns(2)
            queries = c1.slider("Queries (0 = all judged)", 0, 500, 50, 10)
            top_k = c2.slider("top_k", 1, 20, 10)

            use_reranker = st.checkbox(
                "🎯 Use cross-encoder reranker", value=False,
                help="Retrieves a wider candidate pool, then re-scores it with a cross-encoder "
                     "before truncating to top_k -- slower per query, usually more accurate.",
            )
            reranker_model = "cross-encoder/ms-marco-MiniLM-L-6-v2"
            if use_reranker:
                reranker_model = st.text_input("Reranker model", value=reranker_model)

            if st.button("📈 Score selected", type="primary", disabled=not chosen):
                out = {}
                with st.spinner("Scoring…"):
                    for name in chosen:
                        try:
                            out[name] = service.score_dataset(
                                name, base_url=base_url, embedder=embedder,
                                queries=queries, top_k=top_k,
                                use_reranker=use_reranker, reranker_model=reranker_model)
                        except Exception as exc:  # noqa: BLE001
                            st.error(f"{name}: {type(exc).__name__}: {exc}")
                st.session_state.bench_results = out

        results = st.session_state.get("bench_results")
        if results:
            st.divider()
            for name, res in results.items():
                st.markdown(
                    f"**{name}** — {res['queries']} queries, {res['docs']} docs · "
                    f"model `{res.get('embedding_model', 'unknown')}`"
                    + (f" (dim {res['dimension']})" if res.get("dimension") else "")
                    + (f" · 🎯 reranked with `{res['reranker_model']}`" if res.get("use_reranker") else "")
                )
                if res.get("indexed_at"):
                    st.caption(f"Indexed at {res['indexed_at']}")
                df = _metrics_dataframe(res["reports"], res["top_k"])
                st.dataframe(df.style.format("{:.4f}"), use_container_width=True)
                score_cols = [c for c in df.columns if not c.lower().startswith(("p50", "p95"))]
                st.bar_chart(df[score_cols])

                # ── Save this run for later A/B comparison ─────────────────
                existing = service.load_runs(name)
                with st.expander(f"🏷️ Save '{name}' run to comparison history ({len(existing)} saved so far)"):
                    label_key, notes_key = f"label-{name}", f"notes-{name}"
                    suggested = f"run-{len(existing) + 1}"
                    if res.get("use_reranker"):
                        suggested += "-reranked"
                    default_label = st.session_state.get(label_key) or suggested
                    label = st.text_input("Label (what's different about this run?)",
                                          value=default_label, key=label_key,
                                          placeholder="baseline, +reranker, bge-large, ...")
                    notes = st.text_input("Notes (optional)", key=notes_key,
                                          placeholder="e.g. added cross-encoder rerank over top 50")
                    if st.button("💾 Save to history", key=f"save-run-{name}"):
                        service.save_run(
                            label.strip() or default_label, name, res["reports"],
                            embedding_model=res.get("embedding_model"),
                            dimension=res.get("dimension"),
                            top_k=res["top_k"], queries=res["queries"], docs=res["docs"],
                            notes=notes.strip(),
                            config={
                                "use_reranker": res.get("use_reranker", False),
                                "reranker_model": res.get("reranker_model"),
                            },
                        )
                        st.success(f"Saved as '{label.strip() or default_label}'. See the Compare tab.")

            if len(results) > 1:
                st.markdown("**Mean nDCG@10 across datasets**")
                models_used = sorted({r.get("embedding_model", "unknown") for r in results.values()})
                if len(models_used) > 1:
                    st.caption(f"⚠️ Mixing results from different models: {', '.join(models_used)}")
                means = {s: sum(r["reports"][s]["ndcg"] for r in results.values()) / len(results)
                         for s in ("dense", "sparse", "hybrid")}
                st.dataframe(pd.DataFrame(means, index=["mean nDCG@10"]).T.style.format("{:.4f}"),
                             use_container_width=True)

            col_json, col_csv, col_save = st.columns(3)
            col_json.download_button("⬇️ Results (JSON)",
                                     data=service.results_to_json(results),
                                     file_name="beir_results.json", mime="application/json",
                                     use_container_width=True)
            col_csv.download_button("⬇️ Results (CSV)",
                                    data=service.results_to_csv(results),
                                    file_name="beir_results.csv", mime="text/csv",
                                    use_container_width=True)
            if col_save.button("💾 Save snapshot", use_container_width=True):
                path = service.save_results(results)
                st.success(f"Saved to {path}")

    # ── Compare ───────────────────────────────────────────────────────────
    with tab_compare:
        _render_compare_tab()

    # ── Retrieval Eval (human-judged, over YOUR indexed corpus) ────────────
    with tab_eval:
        retrieval_eval.render(components)

    # ── Batch (index + score every dataset in one run) ─────────────────────
    with tab_batch:
        _render_batch_tab(components, base_url, rows)


def _render_batch_tab(components: dict, base_url: str, rows: list[dict]) -> None:
    """Index (if needed) + score EVERY known dataset in one run, then export all
    metrics together. Reuses service.batch_run (which reuses index_dataset /
    score_dataset) and the same _metrics_dataframe + export helpers as the Score
    tab, so batch output is identical in shape to a single-dataset run."""
    st.caption(
        "One click: index every selected dataset (skipping ones already indexed "
        "unless you force a rebuild), score each, and export all metrics together "
        "as JSON or CSV. Long-running — full corpora download from HuggingFace on "
        "first index."
    )

    embedder = components["embedder"]
    all_names = [r["name"] for r in rows]
    chosen = st.multiselect("Datasets", all_names, default=all_names, key="batch_datasets")

    c1, c2, c3, c4 = st.columns(4)
    docs = c1.number_input("Docs/dataset (0 = full)", 0, 200000, 0, 100, key="batch_docs")
    queries = c2.slider("Queries (0 = all judged)", 0, 500, 50, 10, key="batch_queries")
    top_k = c3.slider("top_k", 1, 20, 10, key="batch_top_k")
    embed_w = c4.number_input("Embed workers", 1, 16, 8, key="batch_embed_w")

    c5, c6 = st.columns(2)
    force = c5.checkbox("Force re-index already-indexed datasets", value=False, key="batch_force")
    use_reranker = c6.checkbox("🎯 Use cross-encoder reranker", value=False, key="batch_reranker")

    if st.button("🚀 Run batch", type="primary", disabled=not chosen or runstate.is_indexing()):
        progress = st.progress(0.0, text="Starting…")
        status_line = st.empty()
        event_log = st.container()
        current = [""]  # mutable so the index callback knows which dataset it's on

        def on_start(name: str) -> None:
            current[0] = name
            status_line.info(f"▶️ {name}: indexing / scoring…")

        def on_index(done: int, total: int, dps: float) -> None:
            frac = (done / total) if total else 0.0
            progress.progress(min(frac, 1.0), text=f"{current[0]}: {done}/{total} docs · {dps:.1f}/s")

        def on_done(name: str, result: dict | None, error: str | None) -> None:
            if error is not None:
                event_log.error(f"❌ {name}: {error}")
            else:
                event_log.success(
                    f"✅ {name}: {result['queries']} queries, {result['docs']} docs — "
                    f"hybrid nDCG@{result['top_k']} = {result['reports']['hybrid']['ndcg']:.4f}"
                )

        try:
            with runstate.indexing("BEIR batch"):
                with st.spinner("Running batch over all selected datasets…"):
                    results = service.batch_run(
                        base_url=base_url, embedder=embedder, datasets=chosen,
                        docs=int(docs), queries=int(queries), top_k=int(top_k), force=force,
                        use_reranker=use_reranker, embed_workers=int(embed_w),
                        index_progress_cb=on_index, on_dataset_start=on_start,
                        on_dataset_done=on_done,
                    )
            progress.progress(1.0, text="Batch complete")
            st.session_state.batch_results = results
        except RuntimeError as exc:
            st.warning(str(exc))

    results = st.session_state.get("batch_results")
    if results:
        st.divider()
        st.markdown(f"### Batch results · {len(results)} dataset(s)")
        for name, res in results.items():
            st.markdown(
                f"**{name}** — {res['queries']} queries, {res['docs']} docs · "
                f"model `{res.get('embedding_model', 'unknown')}`"
                + (f" · 🎯 reranked" if res.get("use_reranker") else "")
            )
            df = _metrics_dataframe(res["reports"], res["top_k"])
            st.dataframe(df.style.format("{:.4f}"), use_container_width=True)

        if len(results) > 1:
            st.markdown("**Mean nDCG@10 across datasets**")
            means = {s: sum(r["reports"][s]["ndcg"] for r in results.values()) / len(results)
                     for s in ("dense", "sparse", "hybrid")}
            st.dataframe(pd.DataFrame(means, index=["mean nDCG@10"]).T.style.format("{:.4f}"),
                         use_container_width=True)

        col_json, col_csv, col_save = st.columns(3)
        col_json.download_button("⬇️ All results (JSON)",
                                 data=service.results_to_json(results),
                                 file_name="beir_batch_results.json", mime="application/json",
                                 use_container_width=True)
        col_csv.download_button("⬇️ All results (CSV)",
                                data=service.results_to_csv(results),
                                file_name="beir_batch_results.csv", mime="text/csv",
                                use_container_width=True)
        if col_save.button("💾 Save snapshot", use_container_width=True, key="batch_save"):
            path = service.save_results(results)
            st.success(f"Saved to {path}")


def _render_compare_tab() -> None:
    st.caption(
        "Every run you save in the Score tab lands here. Add a feature (reranker, "
        "a different embedding model, ...), score again, save with a label describing "
        "what changed, and watch the trend below or diff any two runs directly."
    )

    all_runs = service.load_runs()
    if not all_runs:
        st.info("Nothing saved yet. Score a dataset in the previous tab and click "
                "'Save to history' to start tracking.")
        return

    datasets = sorted({r["dataset"] for r in all_runs})
    dataset = st.selectbox("Dataset", datasets, key="compare-dataset")
    runs = [r for r in all_runs if r["dataset"] == dataset]  # already oldest-first

    strategies = sorted({s for r in runs for s in (r.get("reports") or {})})
    strategy = st.selectbox("Strategy", strategies, index=strategies.index("hybrid") if "hybrid" in strategies else 0,
                            key="compare-strategy")

    # ── Trend across every saved run for this dataset+strategy ─────────────
    st.markdown("### Trend across saved runs")
    metric_key = st.selectbox(
        "Metric", list(service.METRICS.keys()),
        format_func=lambda k: service.METRICS[k]["label"],
        index=list(service.METRICS.keys()).index("ndcg"),
        key="compare-metric",
    )
    trend_rows = []
    for r in runs:
        val = (r.get("reports") or {}).get(strategy, {}).get(metric_key)
        if val is not None:
            trend_rows.append({"run": r["label"], "value": val})
    if trend_rows:
        trend_df = pd.DataFrame(trend_rows).set_index("run")
        st.line_chart(trend_df)
        first, last = trend_df["value"].iloc[0], trend_df["value"].iloc[-1]
        higher_is_better = service.METRICS[metric_key]["higher_is_better"]
        improved = (last > first) if higher_is_better else (last < first)
        arrow = "📈" if improved else ("📉" if last != first else "➡️")
        st.caption(f"{arrow} First saved run → latest: {first:.4f} → {last:.4f} "
                   f"({'+' if last >= first else ''}{last - first:.4f})")
    else:
        st.info(f"No saved runs have '{strategy}' results for this metric.")

    st.divider()

    # ── A/B: diff any two saved runs ────────────────────────────────────────
    st.markdown("### A/B: compare two runs")
    options = {f"{r['label']} · {r['saved_at'][:19]}": r for r in runs}
    labels = list(options.keys())
    c1, c2 = st.columns(2)
    a_label = c1.selectbox("Run A (baseline)", labels, index=0, key="compare-a")
    b_label = c2.selectbox("Run B (candidate)", labels, index=len(labels) - 1, key="compare-b")
    run_a, run_b = options[a_label], options[b_label]

    if run_a["run_id"] == run_b["run_id"]:
        st.caption("Pick two different runs to see a diff.")
    else:
        delta_rows = service.compare_runs(run_a, run_b, strategy)
        if not delta_rows:
            st.warning(f"Neither run has '{strategy}' results in common.")
        else:
            # Disambiguated column names: two saved runs can share the same
            # label (e.g. re-running "baseline" twice), so the bare label
            # alone isn't a safe dict/column key here.
            col_a, col_b = f"{run_a['label']} (A)", f"{run_b['label']} (B)"
            delta_df = pd.DataFrame(delta_rows).set_index("label")[["a", "b", "delta", "delta_pct"]]
            delta_df.columns = [col_a, col_b, "Δ", "Δ%"]

            def _color_row(row):
                improved = next(r["improved"] for r in delta_rows if r["label"] == row.name)
                color = "color: #2e7d32" if improved else "color: #c62828"
                return [color if col in ("Δ", "Δ%") else "" for col in row.index]

            st.dataframe(
                delta_df.style.format({col_a: "{:.4f}", col_b: "{:.4f}",
                                       "Δ": "{:+.4f}", "Δ%": "{:+.1f}%"}).apply(_color_row, axis=1),
                use_container_width=True,
            )
            bar_df = pd.DataFrame({
                col_a: {r["label"]: r["a"] for r in delta_rows if r["metric"] not in ("p50", "p95")},
                col_b: {r["label"]: r["b"] for r in delta_rows if r["metric"] not in ("p50", "p95")},
            })
            if not bar_df.empty:
                st.bar_chart(bar_df)

            for run, col_label in ((run_a, "A"), (run_b, "B")):
                if run.get("notes"):
                    st.caption(f"**{col_label}** ({run['label']}): {run['notes']}")

    st.divider()

    # ── Full history table + cleanup ────────────────────────────────────────
    with st.expander(f"🧾 All saved runs for '{dataset}' ({len(runs)})"):
        hist_df = pd.DataFrame([{
            "label": r["label"], "saved_at": r["saved_at"][:19],
            "embedding_model": r.get("embedding_model") or "—",
            "reranker": (r.get("config") or {}).get("reranker_model") or "—",
            "top_k": r.get("top_k"), "queries": r.get("queries"), "docs": r.get("docs"),
            "notes": r.get("notes") or "—",
        } for r in runs])
        st.dataframe(hist_df, hide_index=True, use_container_width=True)

        to_delete = st.selectbox("Delete a run", ["—"] + [r["label"] for r in runs], key="compare-delete")
        if to_delete != "—" and st.button("🗑️ Delete selected run"):
            target = next(r for r in runs if r["label"] == to_delete)
            service.delete_run(target["run_id"])
            st.success(f"Deleted '{to_delete}'.")
            st.rerun()
