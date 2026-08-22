"""Dense retrieval over the existing PgVectorStore."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import numpy as np

from omnifile.modules.retrieval.contracts.search_interface import IRetriever
from omnifile.modules.shared.schemas import RetrievalCandidate
from omnifile.modules.storage.infrastructure.vectore_store_repo import EmptyIndexError

if TYPE_CHECKING:
    from omnifile.modules.embedding.contracts.embedding_service import EmbeddingService
    from omnifile.modules.storage.contracts.vector_store import IVectorStore

logger = logging.getLogger(__name__)

# EmbeddingService.embed is document-shaped (it requires a job_id); a query
# belongs to no job, so a sentinel is passed. Kept local to retrieval so the
# indexing-side contract is untouched.
_QUERY_JOB_ID = "__query__"


class DenseRetriever(IRetriever):
    """Embeds the query and searches the vector store for cosine-nearest chunks."""

    def __init__(self, embedder: "EmbeddingService", vector_store: "IVectorStore") -> None:
        self._embedder = embedder
        self._vector_store = vector_store

    def retrieve(
        self, query: str, top_k: int, allowed_vector_ids: set[int] | None = None
    ) -> list[RetrievalCandidate]:
        vector = np.array(
            self._embedder.embed([{"chunk_id": 0, "text": query}], _QUERY_JOB_ID)[0].vector,
            dtype=np.float32,
        )

        try:
            ids, scores = self._vector_store.search(
                vector, top_k=top_k, allowed_ids=allowed_vector_ids
            )
        except EmptyIndexError:
            # Raised both for a genuinely empty store and for a scoped search
            # whose allowed_vector_ids matched nothing -- either way, no
            # candidates, degrade to empty rather than raising.
            logger.debug(
                "Dense retrieval skipped: %s.",
                "no results in scope" if allowed_vector_ids is not None else "vector store is empty",
            )
            return []

        return [
            RetrievalCandidate(
                vector_id=int(vector_id),
                score=float(score),
                rank=rank,
                source="dense",
            )
            for rank, (vector_id, score) in enumerate(zip(ids, scores), start=1)
        ]
