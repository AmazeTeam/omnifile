from __future__ import annotations

import logging
from typing import Sequence

from sqlalchemy.orm import Session

from modules.storage.contracts.metadata_store import IMetadataStore
from modules.storage.domain.entities import (
    Chunk,
    EmbeddingRecord,
    FileMetadata,
)
from modules.storage.infrastructure.mappers import (
    ChunkMapper,
    EmbeddingMapper,
    FileMapper,
)
from modules.storage.infrastructure.sqlite_model import (
    FileModel,
)

logger = logging.getLogger(__name__)


class SQLiteMetadataStore(IMetadataStore):
    """
    SQLAlchemy-backed implementation of IMetadataStore.

    Design contract
    ---------------
    The session is **injected** by the Unit of Work, which is the sole
    owner of the transaction boundary. This class:

    - NEVER calls ``session.commit()``
    - NEVER calls ``session.rollback()``
    - NEVER calls ``session.close()``
    - Calls ``session.flush()`` only to materialise generated PKs within
      the current transaction without committing.

    This ensures that all writes for a single indexing result are
    committed atomically or rolled back as one.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    # ------------------------------------------------------------------
    # Write operations
    # ------------------------------------------------------------------

    def save_file(self, file: FileMetadata) -> int:
        """
        Persist a file record and return the generated database ID.
        """
        model = FileMapper.to_model(file)
        self._session.add(model)
        self._session.flush()  # populate model.id without committing
        logger.debug("Flushed file: id=%d path=%s", model.id, file.path)
        return model.id

    def update_file(self, file: FileMetadata) -> None:
        """Update an existing file record in-place."""
        if file.id is None:
            raise ValueError("Cannot update a FileMetadata with no id.")

        model = self._session.get(FileModel, file.id)
        if model is None:
            raise ValueError(f"File with id={file.id} not found.")

        FileMapper.update_model(model, file)
        self._session.flush()
        logger.debug("Updated file: id=%d", file.id)

    def save_chunks(self, chunks: Sequence[Chunk]) -> list[int]:
        """
        Persist chunks and return the list of generated database IDs.

        Chunks are added individually (not bulk_insert_mappings) so that
        SQLAlchemy populates the ``id`` attribute on each model instance
        after flush — enabling the caller to build EmbeddingRecord links.
        """
        models = [ChunkMapper.to_model(c) for c in chunks]
        for model in models:
            self._session.add(model)

        self._session.flush()

        ids = [model.id for model in models]
        logger.debug("Flushed %d chunks, ids=%s", len(ids), ids)
        return ids

    def save_embedding_records(
        self,
        records: Sequence[EmbeddingRecord],
    ) -> None:
        """Persist embedding metadata records."""
        models = [EmbeddingMapper.to_model(r) for r in records]
        for model in models:
            self._session.add(model)
        self._session.flush()
        logger.debug("Flushed %d embedding records.", len(records))

    # ------------------------------------------------------------------
    # Read operations
    # ------------------------------------------------------------------

    def get_file(self, file_id: int) -> FileMetadata | None:
        from modules.storage.infrastructure.sqlite_model import FileModel
        model = self._session.get(FileModel, file_id)
        return FileMapper.to_entity(model) if model else None

    def get_file_by_hash(self, file_hash: str) -> FileMetadata | None:
        from modules.storage.infrastructure.sqlite_model import FileModel
        model = (
            self._session.query(FileModel)
            .filter_by(file_hash=file_hash)
            .one_or_none()
        )
        return FileMapper.to_entity(model) if model else None

    def delete_file(self, file_id: int) -> None:
        from modules.storage.infrastructure.sqlite_model import FileModel
        model = self._session.get(FileModel, file_id)
        if model:
            self._session.delete(model)
            self._session.flush()
            logger.debug("Marked file for deletion: id=%d", file_id)