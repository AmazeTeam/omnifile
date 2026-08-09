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

    def get_max_chunk_index(self, job_id: str) -> int:
        """Highest ``chunk_index`` currently stored for this job, or -1 if it
        has none yet. A reprocessed page's new chunks are numbered upward
        from this + 1, so they can never collide with an untouched page's
        existing chunk_index/vector_id -- see stage_workers.ExtractionWorker.

        Concrete default returns -1 (as if nothing were stored), matching
        MetadataDB's no-op-default pattern: an implementation/fake that
        skips this just numbers from 0 every time, degrading to full
        reprocessing rather than colliding with anything.
        """
        return -1

    def get_vector_ids_by_job_and_page(self, job_id: str, page_number: int) -> list[int]:
        """Vector ids owned by exactly this page of this job -- what the
        vector store cleanup needs before deleting/reinserting that page's
        chunks on a page-scoped re-index.

        Concrete default returns [] (nothing to remove).
        """
        return []

    def delete_by_job_id_and_page(self, job_id: str, page_number: int) -> None:
        """Delete only this job's chunks belonging to ``page_number``,
        leaving every other page's chunks untouched.

        Concrete default no-op: an implementation that skips this can't
        page-scope a re-index, only whole-job (the caller must not assume
        page-scoped clearing happened without checking, though in practice
        every real caller is the Postgres adapter, which overrides this).
        """
        return None
