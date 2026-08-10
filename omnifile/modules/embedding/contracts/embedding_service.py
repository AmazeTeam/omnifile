from abc import ABC, abstractmethod

from omnifile.modules.shared.schemas import EmbeddingResult


class EmbeddingServiceError(Exception):
    """Raised by an EmbeddingService adapter for a caller-actionable failure
    (model not installed, server unreachable) -- one exception type regardless
    of which adapter (local, Ollama, ...) is behind the port, so callers
    (settings routes, the indexing pipeline's error handling) don't need to
    know or catch adapter-specific exception types."""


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