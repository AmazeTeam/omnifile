# modules/indexing/contracts/buffer_contracts.py
from abc import ABC, abstractmethod
from typing import Any, List, Optional


class IBuffer(ABC):
    """Generic buffer contract. Each buffer implements save/load/claim its own way."""

    @abstractmethod
    def save(self, record: dict) -> int:
        """Insert a record. Returns the new row ID."""
        pass

    @abstractmethod
    def claim_next(self, from_status: str, to_status: str) -> Optional[dict]:
        """Atomically grab oldest matching record and flip status. Returns record or None."""
        pass

    @abstractmethod
    def update_status(self, record_id: int, status: str, **kwargs) -> None:
        """Update status and optional extra fields (error_code, error_msg, etc.)."""
        pass

    @abstractmethod
    def get_by_job_id(self, job_id: int) -> List[dict]:
        """Get all records belonging to a job."""
        pass

    @abstractmethod
    def delete_by_job_id(self, job_id: int) -> None:
        """Clean up all records for a completed job."""
        pass