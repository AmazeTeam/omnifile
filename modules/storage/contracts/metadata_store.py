from abc import ABC, abstractmethod
from typing import Sequence

from modules.storage.domain.entities import (
    Chunk,
    EmbeddingRecord,
    FileMetadata,
)


class IMetadataStore(ABC):

    @abstractmethod
    def save_file(self, file: FileMetadata) -> int:
        ...

    @abstractmethod
    def update_file(self, file: FileMetadata) -> None:
        ...

    @abstractmethod
    def save_chunks(self, chunks: Sequence[Chunk]) -> list[int]:
        """Persist chunks and return their generated database IDs."""
        ...

    @abstractmethod
    def save_embedding_records(
        self,
        records: Sequence[EmbeddingRecord],
    ) -> None:
        """Persist embedding metadata records."""
        ...

    @abstractmethod
    def get_file(self, file_id: int) -> FileMetadata | None:
        ...

    @abstractmethod
    def get_file_by_hash(self, file_hash: str) -> FileMetadata | None:
        ...

    @abstractmethod
    def delete_file(self, file_id: int) -> None:
        ...