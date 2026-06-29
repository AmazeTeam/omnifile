from abc import ABC, abstractmethod

from modules.storage.application.dtos import IndexingResult


class IUnitOfWork(ABC):
    """
    Abstract Unit of Work.

    Decouples StorageService from the concrete UnitOfWork implementation,
    enabling substitution of alternative transaction strategies
    (e.g., distributed transactions, no-op for testing).
    """

    @abstractmethod
    def commit(self, result: IndexingResult) -> int:
        """
        Persist a complete indexing result atomically.

        Returns the generated file_id.
        """
        ...
