from abc import ABC, abstractmethod

import numpy as np


class IVectorStore(ABC):

    @abstractmethod
    def add(
        self,
        ids: np.ndarray,
        embeddings: np.ndarray,
    ) -> None:
        ...

    @abstractmethod
    def search(
        self,
        query_embedding: np.ndarray,
        top_k: int = 5,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Search for nearest neighbours.

        Returns
        -------
        ids : np.ndarray
            1-D array of chunk IDs sorted by descending score.
        scores : np.ndarray
            1-D array of similarity scores (cosine, range [-1, 1]).
        """
        ...

    @abstractmethod
    def remove(
        self,
        ids: np.ndarray,
    ) -> None:
        ...

    @abstractmethod
    def save(self) -> None:
        ...

    @abstractmethod
    def load(self) -> None:
        ...