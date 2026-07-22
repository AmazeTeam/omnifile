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
    def search(self, query_embedding: np.ndarray, top_k: int = 5) -> tuple:
        """Search for the top-k most similar vectors.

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