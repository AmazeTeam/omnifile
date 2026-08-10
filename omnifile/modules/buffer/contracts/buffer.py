# modules/indexing/contracts/buffer_contracts.py
from abc import ABC, abstractmethod
from typing import List, Optional


# REVIEW FIX (#17): split the former fat IBuffer into a queue port and an artifact port
# so each buffer exposes only the operations it supports (Interface Segregation).
class IJobQueue(ABC):
    """Queue contract for the jobs buffer: supports status-based atomic claiming."""

    @abstractmethod
    def save(self, record: dict) -> str:
        """Insert a job record. Returns the job ID."""
        pass

    @abstractmethod
    def claim_next(self, from_status: str, to_status: str) -> Optional[dict]:
        """Atomically grab oldest matching record and flip status. Returns record or None."""
        pass

    @abstractmethod
    def update_status(self, job_id: str, status: str, **kwargs) -> None:
        """Update status and optional extra fields (error_code, error_msg, etc.)."""
        pass

    @abstractmethod
    def get_by_job_id(self, job_id: str) -> List[dict]:
        """Get all records belonging to a job."""
        pass

    @abstractmethod
    def delete_by_job_id(self, job_id: str) -> None:
        """Clean up all records for a completed job."""
        pass

    @abstractmethod
    def list_by_status(self, status: str) -> List[dict]:
        """All job records currently in ``status`` (oldest first), with
        their full row -- including file_path, error_code, error_msg for a
        failed job. Promoted from JobsBuffer's own extra method so callers
        outside the stage-worker claim loop (e.g. Library's failure view)
        can depend on the interface, not the concrete class."""
        pass

    def get_many(self, job_ids: List[str]) -> List[dict]:
        """Job rows for several ids in one round trip.

        Status polling needs a handful of jobs at once; looping ``get_by_job_id``
        makes that N queries on a request that runs every couple of seconds.
        Concrete default does exactly that loop so lightweight fakes still work;
        the real buffer overrides it with a single statement.
        """
        rows: List[dict] = []
        for job_id in job_ids:
            rows.extend(self.get_by_job_id(job_id))
        return rows

    @abstractmethod
    def list_by_path_prefix(self, prefix: str) -> List[dict]:
        """Every job whose file_path starts with ``prefix``, regardless of
        status. A failed job never reaches permanent metadata storage (it
        errors before the storage stage), so MetadataDB's own path-prefix
        lookup can't find it -- this is what "remove folder" needs to also
        clean up failed/stuck jobs, not just successfully-indexed ones."""
        pass


class IImageJobQueue(ABC):
    """Queue for extracted (embedded) images: many rows can share one parent
    job_id, and each row still supports atomic status-based claiming."""

    @abstractmethod
    def save(self, record: dict) -> str:
        """Insert an extracted-image record. Returns the image ID."""
        pass

    def save_many(self, records: List[dict]) -> None:
        """Insert many records. Override for a batched, single-transaction write."""
        for record in records:
            self.save(record)

    @abstractmethod
    def claim_next(self, from_status: str, to_status: str) -> Optional[dict]:
        """Atomically grab oldest matching record and flip status. Returns record or None."""
        pass

    @abstractmethod
    def update_status(self, image_id: str, status: str, **kwargs) -> None:
        """Update status and optional extra fields (error_code, error_msg, etc.)."""
        pass

    @abstractmethod
    def get_by_job_id(self, job_id: str) -> List[dict]:
        """Get all extracted images belonging to one parent document job."""
        pass

    def list_by_status(self, status: str) -> List[dict]:
        """All image rows currently in ``status`` (oldest first).

        Promoted from the concrete queue so callers outside the claim loop can
        depend on the port: a document whose image permanently failed still
        completes (the barrier releases it), so this is the only way to tell a
        fully-indexed document from one that silently lost a diagram.

        Concrete default so lightweight test fakes need not implement it.
        """
        return []

    def counts_by_job(self, job_ids: List[str]) -> dict:
        """``{job_id: total image rows}`` for the given jobs, in one round trip.

        Same reasoning as ``IJobQueue.get_many``: the alternative is one query
        per job on a polled endpoint. Concrete default loops; the real queue
        aggregates in SQL.
        """
        return {job_id: len(self.get_by_job_id(job_id)) for job_id in job_ids}

    @abstractmethod
    def delete_by_job_id(self, job_id: str) -> None:
        """Clean up all extracted-image records for a completed job."""
        pass

    def delete_by_job_id_and_page(self, job_id: str, page_number: int) -> None:
        """Delete only this job's extracted-image records on ``page_number``,
        leaving every other page's images untouched. Used when a page-scoped
        re-index reprocesses one page of a document -- see
        stage_workers.ExtractionWorker.run_once.

        Concrete default no-op, matching the buffer/store pattern elsewhere:
        an implementation that skips this just can't page-scope a re-index.
        """
        return None

    def get_max_image_index(self, job_id: str) -> int:
        """Highest ``image_index`` currently stored for this job, or -1 if
        none. Extractor.extract_images() recounts indices from scratch every
        call, purely for within-call dedup -- on a page-scoped re-index,
        pages left untouched keep their OLD rows sitting there, so a fresh
        recount could reassign an already-used index to an unrelated new
        image and collide on ``image_id`` (silently dropped by
        ON CONFLICT DO NOTHING). Renumbering new images upward from this + 1
        makes that structurally impossible, the same reasoning as
        ChunkStore.get_max_chunk_index. See stage_workers.ExtractionWorker.

        Concrete default returns -1, degrading to "number from 0" -- correct
        for a first-time index. An implementation that skips this AND is
        used with page-scoped re-indexing can reintroduce the collision this
        method exists to prevent; ExtractionWorker only relies on it when
        page-skip machinery (chunk_store/vector_store/vector_buffer/
        metadata_db) is fully wired, same guard as the chunk-numbering side.
        """
        return -1


class IArtifactBuffer(ABC):
    """Buffer contract for pipeline artifacts (metadata, chunks, vectors):
    write / read / cleanup only -- no status-based claiming."""

    @abstractmethod
    def save(self, record: dict) -> str:
        """Insert a record. Returns the job ID."""
        pass

    # Deliberately NOT abstract: buffers holding one row per job (metadata) are
    # correct with this default, while the many-rows-per-job buffers (chunks,
    # vectors) override it to write the whole batch in a single transaction --
    # one lock acquisition and one commit instead of one per row.
    def save_many(self, records: List[dict]) -> None:
        """Insert many records. Override for a batched, single-transaction write."""
        for record in records:
            self.save(record)

    @abstractmethod
    def get_by_job_id(self, job_id: str) -> List[dict]:
        """Get all records belonging to a job."""
        pass

    @abstractmethod
    def delete_by_job_id(self, job_id: str) -> None:
        """Clean up all records for a job."""
        pass
