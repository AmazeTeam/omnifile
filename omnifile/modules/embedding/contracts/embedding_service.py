from abc import ABC, abstractmethod

from omnifile.modules.embedding.domain.embedding_result import EmbeddingResult

class EmbeddingService(ABC):

    @abstractmethod
    def embed(self, 
              chunks: list,
              job_id: str) -> list[EmbeddingResult]:
        """
        Convert text into numerical vectors.

        Args:
            texts: List of text chunks

        Returns:
            List of embedding vectors
        """
        pass

class MultimodalEmbeddingService(ABC):

    @abstractmethod
    def embed_text(self, chunks: list[dict], job_id: str):
        pass

    @abstractmethod
    def embed_image(self, items: list[dict], job_id: str):
        pass