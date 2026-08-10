"""RAGAS-backed RAG answer evaluation.

Computes faithfulness, answer relevancy, and a hallucination score for a single
(question, answer, contexts) triple using the current RAGAS API. The module is
deliberately standalone — it imports neither the retrieval nor the generation
module, reads its LLM/embedding configuration from the environment, and never
raises: every failure path returns an :class:`EvaluationResult` with ``status``
set, so a caller (e.g. the UI) can render it without a try/except of its own.

Hallucination score
-------------------
RAGAS ships no dedicated "hallucination" metric. Faithfulness measures how well
the answer is grounded in the retrieved contexts, so we report
``hallucination_score = 1 - faithfulness`` and flag it as an approximation via
``EvaluationResult.hallucination_is_approximation``.

Configuration (environment variables, all optional except the key)
------------------------------------------------------------------
* ``GROQ_API_KEYS``       — required; comma-separated OpenAI-compatible key(s)
  RAGAS judges with (same source every other Groq consumer reads, see
  ``config/groq_keys.py`` — the first key is used).
* ``RAGAS_LLM_BASE_URL``  — default ``https://api.groq.com/openai/v1``.
* ``RAGAS_LLM_MODEL``     — default ``llama-3.3-70b-versatile``.
* ``RAGAS_EMBED_MODEL``   — default ``sentence-transformers/all-MiniLM-L6-v2``.
"""
from __future__ import annotations

import logging
import math
import os
import sys
import time
import types
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

_DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
_DEFAULT_MODEL = "llama-3.3-70b-versatile"
_DEFAULT_EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

# Cached, lazily-built RAGAS judge (LLM + embeddings). Building it loads a local
# embedding model, so we keep one per process rather than per evaluate() call.
_JUDGE: dict[str, Any] | None = None


@dataclass
class EvaluationResult:
    """Outcome of a single RAG evaluation.

    ``status`` is ``"ok"`` when metrics were computed, ``"unavailable"`` when the
    evaluator could not run (missing key, RAGAS not installed, empty context),
    or ``"error"`` when it ran but failed. Metric fields are ``None`` unless
    ``status == "ok"``.
    """

    faithfulness: float | None
    answer_relevancy: float | None
    hallucination_score: float | None
    evaluation_time_seconds: float
    status: str = "ok"
    detail: str | None = None
    hallucination_is_approximation: bool = True


def _install_vertexai_shim() -> None:
    """Work around a RAGAS↔langchain-community version skew.

    RAGAS 0.4.x eagerly imports ``langchain_community.chat_models.vertexai``,
    which the installed (sunset) langchain-community no longer provides, so
    ``import ragas`` fails outright. We register a stub for that one unused
    symbol before importing RAGAS. The stub is never instantiated — we judge
    with a Groq/OpenAI-compatible model, not VertexAI. Harmless no-op once a
    compatible langchain-community is installed.
    """
    name = "langchain_community.chat_models.vertexai"
    if name in sys.modules:
        return
    try:  # if the real module exists, do nothing
        __import__(name)
        return
    except Exception:  # noqa: BLE001 - any failure means we must shim
        stub = types.ModuleType(name)
        stub.ChatVertexAI = type("ChatVertexAI", (), {})
        sys.modules[name] = stub
        logger.debug("Installed compatibility shim for %s", name)


def _build_judge() -> dict[str, Any]:
    """Build (once) the RAGAS metric judges from the environment.

    Uses the current instructor-based ``ragas.metrics.collections`` API. Each
    metric issues single-completion (``n=1``) LLM calls, which the Groq
    OpenAI-compatible endpoint requires — the legacy ``ragas.metrics`` path asks
    for ``n>1`` and Groq rejects it.
    """
    global _JUDGE
    if _JUDGE is not None:
        return _JUDGE

    _install_vertexai_shim()

    from openai import AsyncOpenAI
    from ragas.embeddings import HuggingFaceEmbeddings
    from ragas.llms import llm_factory
    from ragas.metrics.collections import AnswerRelevancy, Faithfulness

    from omnifile.config.groq_keys import load_groq_api_keys

    keys = load_groq_api_keys()
    if not keys:
        raise RuntimeError("GROQ_API_KEYS is not set")
    api_key = keys[0]

    # The collections metrics score via the async path (``agenerate``), so the
    # instructor LLM needs an async client even though we call the sync wrapper.
    client = AsyncOpenAI(
        base_url=os.environ.get("RAGAS_LLM_BASE_URL", _DEFAULT_BASE_URL),
        api_key=api_key,
    )
    llm = llm_factory(
        os.environ.get("RAGAS_LLM_MODEL", _DEFAULT_MODEL),
        provider="openai",
        client=client,
    )
    embeddings = HuggingFaceEmbeddings(
        model=os.environ.get("RAGAS_EMBED_MODEL", _DEFAULT_EMBED_MODEL)
    )
    _JUDGE = {
        "faithfulness": Faithfulness(llm=llm),
        "answer_relevancy": AnswerRelevancy(llm=llm, embeddings=embeddings),
    }
    logger.info("RAGAS judge initialised.")
    return _JUDGE


def _clean(value: Any) -> float | None:
    """Coerce a RAGAS score to a plain float in [0, 1], or None if unusable."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return max(0.0, min(1.0, number))


def _metric_value(result: Any) -> float | None:
    """Coerce a RAGAS ``MetricResult`` (or bare number) to a float in [0, 1]."""
    return _clean(getattr(result, "value", result))


def _score_metric(metric: Any, name: str, **kwargs: Any) -> float | None:
    """Run one collections metric synchronously; return None on any failure."""
    try:
        return _metric_value(metric.score(**kwargs))
    except Exception:  # noqa: BLE001 - a single metric must not sink the rest
        logger.exception("RAGAS metric %r failed.", name)
        return None


def evaluate(
    question: str,
    answer: str,
    contexts: list[str],
    reference: str | None = None,
) -> EvaluationResult:
    """Evaluate one RAG answer with RAGAS.

    Args:
        question: The user's question.
        answer: The generated answer to score.
        contexts: The retrieved passages the answer was grounded in.
        reference: Optional ground-truth answer (unused by faithfulness/relevancy
            but accepted for API stability and future metrics).

    Returns:
        An :class:`EvaluationResult`. Always returns — never raises. On any
        failure the metric fields are ``None`` and ``status``/``detail`` explain
        why, so the caller can render the outcome unconditionally.
    """
    started = time.perf_counter()

    if not answer or not answer.strip():
        return EvaluationResult(None, None, None, 0.0, "unavailable", "Empty answer.")
    clean_contexts = [c for c in (contexts or []) if c and c.strip()]
    if not clean_contexts:
        return EvaluationResult(
            None, None, None, time.perf_counter() - started,
            "unavailable", "No retrieved contexts to evaluate against.",
        )

    try:
        judge = _build_judge()
    except Exception as exc:  # noqa: BLE001 - missing key / RAGAS not installed
        logger.warning("RAG evaluation unavailable: %s", exc)
        return EvaluationResult(
            None, None, None, time.perf_counter() - started,
            "unavailable", str(exc),
        )

    # Each metric is scored independently so one failing (e.g. a parse error on
    # a single call) still yields the other rather than losing both.
    faith = _score_metric(
        judge["faithfulness"], "faithfulness",
        user_input=question, response=answer, retrieved_contexts=clean_contexts,
    )
    relevancy = _score_metric(
        judge["answer_relevancy"], "answer_relevancy",
        user_input=question, response=answer,
    )

    hallucination = None if faith is None else round(1.0 - faith, 4)
    elapsed = time.perf_counter() - started

    if faith is None and relevancy is None:
        return EvaluationResult(
            None, None, None, elapsed, "error", "RAGAS returned no usable scores.",
        )

    logger.info(
        "RAG evaluation done in %.2fs (faithfulness=%s, answer_relevancy=%s).",
        elapsed, faith, relevancy,
    )
    return EvaluationResult(
        faithfulness=faith,
        answer_relevancy=relevancy,
        hallucination_score=hallucination,
        evaluation_time_seconds=elapsed,
        status="ok",
    )
