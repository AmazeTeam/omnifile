from abc import ABC, abstractmethod

from omnifile.modules.shared.schemas import ChunkRecord


class ChunkStore(ABC):
    """Permanent chunk store keyed by the vector id.

    Kept separate from ``MetadataDB``: metadata is one row per file, chunks are
    many rows per file, so they are different grains of data (Interface
    Segregation, same reasoning as the IJobQueue / IArtifactBuffer split).
    """

    @abstractmethod
    def save_many(self, records: list[ChunkRecord]) -> None:
        """Insert or update chunks. Idempotent, so re-indexing a job is safe."""
        pass

    @abstractmethod
    def get_by_vector_ids(self, vector_ids: list[int]) -> list[ChunkRecord]:
        """Resolve search hits back to citable chunks. The read path for citations."""
        pass

    @abstractmethod
    def get_all(self) -> list[ChunkRecord]:
        """Every stored chunk. Used to build the sparse (BM25) corpus.

        Loads the whole corpus into memory -- fine at current scale, but this is
        the first thing to revisit when the index grows large.
        """
        pass

    @abstractmethod
    def get_vector_ids_by_job(self, job_id: str) -> list[int]:
        """Exact vector ids a job owns -- what cleanup needs to purge it from the vector store."""
        pass

    @abstractmethod
    def delete_by_job_id(self, job_id: str) -> None:
        """Delete every chunk belonging to a job."""
        pass
