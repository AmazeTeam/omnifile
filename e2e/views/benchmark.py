"""Benchmark view — BEIR index/score/results. Evaluation-only; never the LLM.

Reuses the same PostgreSQL/pgvector pipeline but against isolated per-dataset stores
(`omnifile_beir_<x>` + data/beir/<x>/). Shares the product embedder (same model).
"""
from __future__ import annotations

import json
import os

import pandas as pd
import streamlit as st

from omnifile.modules.benchmark import service

from e2e.lib import components as C
from e2e.lib import runstate


def _base_url() -> str | None:
    return os.environ.get("METADATA_DATABASE_URL")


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

    tab_index, tab_score = st.tabs(["① Index", "② Score"])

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

            if st.button("📈 Score selected", type="primary", disabled=not chosen):
                out = {}
                with st.spinner("Scoring…"):
                    for name in chosen:
                        try:
                            out[name] = service.score_dataset(
                                name, base_url=base_url, embedder=embedder,
                                queries=queries, top_k=top_k)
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
                )
                if res.get("indexed_at"):
                    st.caption(f"Indexed at {res['indexed_at']}")
                df = pd.DataFrame({
                    strat: {
                        f"nDCG@{res['top_k']}": r["ndcg"], "Recall": r["recall"],
                        "MRR": r["mrr"], "p50 ms": r["p50"], "p95 ms": r["p95"],
                    } for strat, r in res["reports"].items()
                }).T
                st.dataframe(df.style.format("{:.4f}"), use_container_width=True)
                st.bar_chart(df[[f"nDCG@{res['top_k']}", "Recall", "MRR"]])

            if len(results) > 1:
                st.markdown("**Mean nDCG@10 across datasets**")
                models_used = sorted({r.get("embedding_model", "unknown") for r in results.values()})
                if len(models_used) > 1:
                    st.caption(f"⚠️ Mixing results from different models: {', '.join(models_used)}")
                means = {s: sum(r["reports"][s]["ndcg"] for r in results.values()) / len(results)
                         for s in ("dense", "sparse", "hybrid")}
                st.dataframe(pd.DataFrame(means, index=["mean nDCG@10"]).T.style.format("{:.4f}"),
                             use_container_width=True)

            col_dl, col_save = st.columns(2)
            col_dl.download_button("⬇️ Download results (JSON)",
                                   data=json.dumps(results, indent=2),
                                   file_name="beir_results.json", mime="application/json",
                                   use_container_width=True)
            if col_save.button("💾 Save results", use_container_width=True):
                path = service.save_results(results)
                st.success(f"Saved to {path}")
