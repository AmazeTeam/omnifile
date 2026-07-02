import numpy as np
import faiss
from abc import ABC, abstractmethod
from pathlib import Path


class IVectorStore(ABC):
    """Abstract contract for a vector storage backend."""

    @abstractmethod
    def add(self, ids: np.ndarray, embeddings: np.ndarray) -> None:
        """Add a batch of vectors to the store."""
        pass

    @abstractmethod
    def search(self, query_embedding: np.ndarray, top_k: int = 5) -> tuple:
        """Search for the top-k most similar vectors."""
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