from abc import ABC, abstractmethod
from typing import List, Optional

from omnifile.modules.shared.schemas import (
    BasicMetadata,
    InferredMetadata,
    MetadataRecord,
)


class MetadataDB(ABC):
    """Permanent metadata database keyed by indexing job_id."""

    @abstractmethod
    def upsert_basic(self, job_id: str, metadata: BasicMetadata) -> None:
        """Insert or update filesystem-derived metadata for a job."""
        pass

    @abstractmethod
    def upsert_inferred(self, job_id: str, metadata: InferredMetadata) -> None:
        """Insert or update content-derived metadata for a job."""
        pass

    @abstractmethod
    def exists(self, job_id: str) -> bool:
        """True if metadata for this job_id is already persisted."""
        pass

    @abstractmethod
    def get_by_job_id(self, job_id: str) -> Optional[MetadataRecord]:
        """Return the combined metadata record for a job, or None if missing."""
        pass

    @abstractmethod
    def delete_by_job_id(self, job_id: str) -> bool:
        """Delete metadata for a job. Returns True if a row was removed."""
        pass

    @abstractmethod
    def list_job_ids_by_path_prefix(self, prefix: str) -> List[str]:
        """job_ids for every file whose path starts with ``prefix``.

        Supports Library's "remove folder" -- there is no first-class folder/
        source concept in this store (paths are flat), so removing everything
        under a folder means resolving its job_ids here first, then deleting
        each one from every store that holds a copy (see apps/api's caller).
        """
        pass

    def count_files(self) -> int:
        """How many files are permanently indexed.

        Answers "is there anything to search?" -- which the job queue cannot,
        because it is transient: housekeeping prunes completed jobs after their
        retention window, so a fully-indexed corpus reports zero jobs. Only the
        permanent store knows.

        Concrete default (like ``update_path``) so lightweight test fakes need
        not implement it.
        """
        return 0

    def update_path(self, job_id: str, new_path: str) -> None:
        """Update a file's stored path after it is moved on disk.

        Concrete no-op by default so lightweight implementations (test fakes)
        need not persist it. The permanent adapter overrides this to keep
        search "Open file" and citations pointing at the moved file. Additive:
        no existing behavior or implementation changes.
        """
        return None
