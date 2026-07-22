from langchain_text_splitters import RecursiveCharacterTextSplitter

from omnifile.modules.chunker.contracts.chunker import IChunker
from omnifile.modules.shared.schemas import ChunkData


class RecursiveChunker(IChunker):
    """Proof-of-concept chunker using LangChain's recursive splitter."""

    def __init__(self, chunk_size: int = 512, chunk_overlap: int = 128):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def chunk(self, text: str, job_id: str) -> list[ChunkData]:
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
            length_function=len,
            separators=["\n\n", "\n", " ", ""]
        )

        chunks = splitter.split_text(text)

        return [
            ChunkData(
                job_id=job_id,
                chunk_index=i,
                text=chunk,
                start_offset=self._find_offset(text, chunk, i),
                end_offset=self._find_offset(text, chunk, i) + len(chunk),
            )
            for i, chunk in enumerate(chunks)
        ]

    def _find_offset(self, full_text: str, chunk: str, chunk_index: int) -> int:
        """Approximate character offset of chunk in original text."""
        if chunk_index == 0:
            return 0
        # Simple approximation: search for chunk start in remaining text
        try:
            return full_text.index(chunk)
        except ValueError:
            return -1  # fallback if chunk was transformed during split
