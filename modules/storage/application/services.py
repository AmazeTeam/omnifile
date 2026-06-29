from __future__ import annotations

from modules.storage.application.dtos import IndexingResult
from modules.storage.contracts.unit_of_work import IUnitOfWork


class StorageService:
    """
    Application service responsible for persisting indexing results.

    Workers should only communicate with this class.

    ``StorageService`` depends on the ``IUnitOfWork`` abstraction, not the
    concrete ``UnitOfWork``.  This allows injecting a mock unit of work in
    tests without touching any infrastructure code.
    """

    def __init__(
        self,
        unit_of_work: IUnitOfWork,
    ) -> None:
        self._uow = unit_of_work

    def store(
        self,
        result: IndexingResult,
    ) -> int:
        """
        Persist the complete indexing result.

        Returns the generated file_id.
        """
        return self._uow.commit(result)