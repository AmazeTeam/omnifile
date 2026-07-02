from __future__ import annotations

from abc import ABC, abstractmethod

import numpy as np


class IVectorStore(ABC):
    """
    Abstract interface for vector databases.

    Implementations may use FAISS, Milvus, Chroma, Qdrant, etc.
    """

    @abstractmethod
    def add(self, ids: np.ndarray, embeddings: np.ndarray) -> None:
        """
        Add a batch of embeddings to the vector store. 
        """
        ...

    @abstractmethod
    def search(self, query_embedding: np.ndarray, top_k: int = 5) -> tuple[np.ndarray, np.ndarray]:
        """
        Search for the nearest neighbours.

        Returns
        -------  
        ids
            Chunk IDs sorted by similarity.

        scores
            Similarity scores corresponding to each ID.
        """
        ...

    @abstractmethod
    def remove(self, ids: np.ndarray) -> None:
        """Remove vectors by their IDs."""
        ...

    @abstractmethod
    def save(self) -> None:
        """Persist the vector index to disk."""
        ...

    @abstractmethod
    def load(self) -> None:
        """
        Load the vector index from disk.
        """
        ...