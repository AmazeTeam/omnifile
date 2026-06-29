from __future__ import annotations

import logging
from typing import Callable

import numpy as np
from sqlalchemy.orm import Session

from modules.storage.application.dtos import IndexingResult
from modules.storage.contracts.metadata_store import IMetadataStore
from modules.storage.contracts.unit_of_work import IUnitOfWork
from modules.storage.contracts.vector_store import IVectorStore
from modules.storage.domain.entities import EmbeddingRecord

logger = logging.getLogger(__name__)


class UnitOfWork(IUnitOfWork):
    """
    Coordinates metadata and vector persistence as a single logical unit.

    Transaction strategy
    --------------------
    1. A fresh SQLAlchemy session is created for every ``commit()`` call.
       Sessions are never shared between calls (thread-safe by design).

    2. All SQLite operations (file, chunks, embedding records) run inside
       that session and are committed **once** at the end of the metadata
       phase.  Any error before that point triggers a full rollback.

    3. FAISS vectors are added **after** the SQLite commit succeeds.
       FAISS is not transactional, so a compensating ``remove()`` is
       issued if the FAISS ``save()`` fails.  The compensating action
       failure is logged at CRITICAL level so operators know manual
       reconciliation is required.

    Dependency injection
    --------------------
    ``session_factory`` is a callable that returns a new ``Session``.
    This keeps the UoW decoupled from the engine and testable with an
    in-memory SQLite session.

    ``store_factory`` is a callable that accepts a ``Session`` and
    returns an ``IMetadataStore``.  This allows injecting mock stores
    in tests without touching the session factory.
    """

    def __init__(
        self,
        session_factory: Callable[[], Session],
        vector_store: IVectorStore,
        store_factory: Callable[[Session], IMetadataStore] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._vector_store = vector_store
        self._store_factory = store_factory or self._default_store_factory

    @staticmethod
    def _default_store_factory(session: Session) -> IMetadataStore:
        from modules.storage.infrastructure.sqlite_store import SQLiteMetadataStore
        return SQLiteMetadataStore(session)

    def commit(self, result: IndexingResult) -> int:
        """
        Persist the complete indexing result.

        Returns
        -------
        int
            The generated ``file_id`` in the metadata database.

        Raises
        ------
        Any exception raised during SQLite or FAISS persistence.
        The database is always rolled back on SQLite failure.
        """
        logger.info(
            "Starting storage transaction for file: %s",
            result.file.path,
        )

        # Validate at the trust boundary even though __post_init__ already ran.
        result.validate()

        chunk_ids_added: np.ndarray | None = None
        file_id: int = -1

        # ── Phase 1: SQLite — single session, single commit ──────────────
        session = self._session_factory()
        try:
            store = self._store_factory(session)

            # 1a. Persist the file record
            file_id = store.save_file(result.file)

            # 1b. Stamp file_id onto chunks without mutating caller data
            stamped_chunks = []
            for chunk in result.chunks:
                stamped = type(chunk)(
                    **{
                        f: getattr(chunk, f)
                        for f in chunk.__dataclass_fields__
                    }
                )
                stamped.file_id = file_id
                stamped_chunks.append(stamped)

            # 1c. Persist chunks — receive generated IDs
            chunk_db_ids: list[int] = store.save_chunks(stamped_chunks)

            # 1d. Build embedding records linking SQLite chunk IDs to FAISS IDs
            embedding_records = [
                EmbeddingRecord(
                    chunk_id=db_id,
                    vector_store_id=str(faiss_id),
                    embedding_model=result.embedding_model,
                    embedding_dimension=result.vector_dimension,
                )
                for db_id, faiss_id in zip(
                    chunk_db_ids, result.chunk_ids.tolist()
                )
            ]
            store.save_embedding_records(embedding_records)

            # 1e. Commit the entire metadata transaction
            session.commit()

            logger.info(
                "SQLite committed: file_id=%d, chunks=%d",
                file_id,
                len(chunk_db_ids),
            )

        except Exception:
            session.rollback()
            logger.exception(
                "SQLite transaction failed for file=%s. Rolled back.",
                result.file.path,
            )
            raise

        finally:
            session.close()

        # ── Phase 2: FAISS — after SQLite commit ─────────────────────────
        chunk_ids_added = result.chunk_ids
        try:
            self._vector_store.add(result.chunk_ids, result.embeddings)
            self._vector_store.save()
            logger.info(
                "FAISS persisted: file_id=%d, vectors=%d",
                file_id,
                len(result.chunk_ids),
            )

        except Exception:
            # Compensating action: remove the vectors we just added in-memory
            # so FAISS stays consistent with SQLite.
            if chunk_ids_added is not None and len(chunk_ids_added) > 0:
                try:
                    self._vector_store.remove(chunk_ids_added)
                    logger.warning(
                        "FAISS compensating remove succeeded for file_id=%d.",
                        file_id,
                    )
                except Exception:
                    logger.critical(
                        "FAISS compensating remove FAILED for file_id=%d. "
                        "chunk_ids=%s. Manual reconciliation required.",
                        file_id,
                        chunk_ids_added.tolist(),
                    )

            logger.exception(
                "FAISS persistence failed for file_id=%d. "
                "File must be re-indexed.",
                file_id,
            )
            raise

        return file_id