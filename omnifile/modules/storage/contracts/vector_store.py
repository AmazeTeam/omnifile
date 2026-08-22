import numpy as np
# REVIEW FIX (#14): keep the port implementation-agnostic (no pgvector import; it lives only in PgVectorStore)
from abc import ABC, abstractmethod
from pathlib import Path


class IVectorStore(ABC):
    """Abstract contract for a vector storage backend."""

    @abstractmethod
    def add(self, ids: np.ndarray, embeddings: np.ndarray) -> None:
        """Add a batch of vectors to the store.

        REVIEW FIX (#13/#15): ``ids`` are stable int64 identifiers the caller
        derives from each chunk's (job_id, chunk_index) -- e.g. a deterministic
        63-bit hash of f"{job_id}:{chunk_index}". This mapping is finalized at
        integration so search hits can be joined back to chunks/metadata.
        """
        pass

    @abstractmethod
    def search(
        self, query_embedding: np.ndarray, top_k: int = 5, allowed_ids: set[int] | None = None
    ) -> tuple:
        """Search for the top-k most similar vectors.

        ``allowed_ids``, when given, restricts the search to only those
        vector ids -- e.g. a chat scoped to specific files/folders (see
        Query.job_ids). Applied as part of the similarity search itself
        (a WHERE clause ahead of the ORDER BY, for the pgvector adapter),
        not as a post-hoc filter on the results, so a narrow scope doesn't
        starve out real matches that would rank outside an unfiltered top_k.
        None means unfiltered, same convention as every other optional
        filter in this codebase.

        Returns the matched int64 ``ids`` (see :meth:`add`) and their scores.
        """
        pass

    @abstractmethod
    def remove(self, ids: np.ndarray) -> None:
        """Remove vectors by their IDs."""
        pass

    @abstractmethod
    def save(self) -> None:
        """Persist the vector index to disk."""
        pass

    @abstractmethod
    def load(self) -> None:
        """Load the vector index from disk."""
        pass