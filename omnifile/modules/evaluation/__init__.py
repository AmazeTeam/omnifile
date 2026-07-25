"""Standalone RAG evaluation (RAGAS).

Independent of the retrieval and generation modules: it takes plain strings and
returns scores, so it can be reused or removed without touching the pipeline.
"""
from omnifile.modules.evaluation.ragas_eval import EvaluationResult, evaluate

__all__ = ["EvaluationResult", "evaluate"]
