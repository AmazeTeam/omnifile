"""Streamlit rendering for the RAG evaluation dashboard.

Thin view layer over ``omnifile.modules.evaluation.evaluate``: it runs the
evaluation and draws the metrics with native Streamlit components. Kept separate
from the evaluator so the scoring logic stays UI-free and reusable.
"""
from __future__ import annotations

import logging

import streamlit as st

from omnifile.modules.evaluation import EvaluationResult, evaluate

logger = logging.getLogger(__name__)

# 🟢 90–100% · 🟡 70–89% · 🔴 below 70%
_GREEN, _YELLOW, _RED = "🟢", "🟡", "🔴"


def _indicator(fraction: float) -> str:
    """Colour indicator for a metric in [0, 1]."""
    if fraction >= 0.90:
        return _GREEN
    if fraction >= 0.70:
        return _YELLOW
    return _RED


def _metric_cell(title: str, value: float | None, *, higher_is_better: bool = True) -> None:
    """One metric: colour indicator + title, percentage, and a progress bar."""
    if value is None:
        st.metric(title, "—")
        st.caption("not available")
        return
    # The colour reflects quality: for hallucination, low is good, so grade the
    # inverse so a small hallucination score still shows green.
    quality = value if higher_is_better else (1.0 - value)
    st.metric(f"{_indicator(quality)} {title}", f"{value * 100:.1f}%")
    st.progress(value)


def render_evaluation(question: str, answer: str, contexts: list[str]) -> None:
    """Run RAG evaluation for the just-generated answer and render the panel.

    Never raises: any failure is caught and shown as a caption so the surrounding
    page keeps working.

    Args:
        question: The user's question.
        answer: The generated answer.
        contexts: The retrieved passages the answer was grounded in.
    """
    st.markdown("### 📊 RAG Evaluation")
    try:
        with st.spinner("Scoring the answer with RAGAS…"):
            result: EvaluationResult = evaluate(question, answer, contexts)
    except Exception as exc:  # noqa: BLE001 - defensive: evaluate() shouldn't raise
        logger.exception("Evaluation panel failed.")
        st.caption(f"Evaluation unavailable ({type(exc).__name__}).")
        return

    if result.status != "ok":
        note = result.detail or "unavailable"
        (st.info if result.status == "unavailable" else st.warning)(
            f"Evaluation {result.status}: {note}"
        )
        st.caption(f"Evaluation time: {result.evaluation_time_seconds:.2f}s")
        return

    with st.container():
        col1, col2, col3 = st.columns(3)
        with col1:
            _metric_cell("Faithfulness", result.faithfulness)
        with col2:
            _metric_cell("Answer Relevancy", result.answer_relevancy)
        with col3:
            _metric_cell("Hallucination", result.hallucination_score, higher_is_better=False)

        st.caption(
            f"⏱️ Evaluation time: {result.evaluation_time_seconds:.2f}s"
            + ("  ·  Hallucination = 1 − Faithfulness (approximation)"
               if result.hallucination_is_approximation else "")
        )
        with st.expander("What do these mean?"):
            st.markdown(
                "- **Faithfulness** — how well the answer is supported by the retrieved passages.\n"
                "- **Answer Relevancy** — how directly the answer addresses the question.\n"
                "- **Hallucination** — approximated as `1 − Faithfulness`; lower is better.\n\n"
                "Indicators: 🟢 90–100% · 🟡 70–89% · 🔴 below 70%."
            )
