from abc import ABC, abstractmethod
from typing import Optional

from omnifile.modules.shared.schemas import BasicMetadata, InferredMetadata
from omnifile.modules.metadata_storage.domain.entities import MetadataRecord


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
