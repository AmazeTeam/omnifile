from abc import ABC, abstractmethod

from omnifile.modules.shared.schemas import ChunkData


class IChunker(ABC):
    """Split text into chunks with positional metadata."""

    @abstractmethod
    def chunk(self, text: str, job_id: str) -> list[ChunkData]:
        """
        Input: raw text string, job_id for attribution
        Output: list of chunk objects with chunk_index, text, offsets
        """
        pass
