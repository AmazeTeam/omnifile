from __future__ import annotations

import logging
import os
import weakref
from contextlib import contextmanager
from typing import Any

import numpy as np
import psycopg
from pgvector.psycopg import register_vector

from omnifile.modules.shared.db_pool import get_pool
from omnifile.modules.shared.postgres_init import VECTOR_EXTENSION, vectors_table

from ..contracts.vector_store import IVectorStore

logger = logging.getLogger(__name__)



#Custome Exception

class VectorStoreError(Exception):
    """Base exception for the vector store."""


class InvalidEmbeddingError(VectorStoreError):
    """Raised when an embedding has an invalid shape or dtype."""


class EmptyIndexError(VectorStoreError):
    """Raised when searching an empty index."""


class DuplicateVectorError(VectorStoreError):
    """Raised when attempting to add IDs that already exist in the index."""


class DimensionMismatchError(VectorStoreError):
    """Raised when the existing ``vectors`` table has a different, non-empty,
    dimension than configured."""




class PgVectorStore(IVectorStore):
    """
    PostgreSQL/pgvector-backed vector store.

    Features
    --------
    - Cosine similarity via pgvector's ``<=>`` distance operator, on
      L2-normalised vectors.
    - Lives in the same PostgreSQL database as the permanent metadata/chunks
      tables (see shared/postgres_init.py).
    - Duplicate ID detection before insertion (callers must ``remove()``
      existing vectors before re-adding, e.g. during a re-index).
    - Dimension is fixed on the ``vector(N)`` column (pgvector requires a
      static width for indexing). If the table already exists with a
      different width, it is migrated in place when empty (e.g. a redeploy
      with a new embedding model); a non-empty mismatch raises
      ``DimensionMismatchError`` rather than silently corrupting inserts.
    - No index files / sidecar metadata: every write commits immediately, so
      ``save()``/``load()`` are no-ops kept only for interface compatibility.
    """

    def __init__(
        self,
        dimension: int,
        database_url: str | None = None,
        embedding_model: str = "unknown",
    ) -> None:

        if dimension <= 0:
            raise ValueError("Embedding dimension must be positive.")

        self._dimension = dimension
        self._embedding_model = embedding_model
        self.database_url = database_url or os.environ["METADATA_DATABASE_URL"]
        self._pool = get_pool(self.database_url)
        # Which pooled connection objects already have the pgvector numpy
        # adapter registered -- register_vector() itself queries pg_type for
        # the 'vector' OID, so re-running it on every borrow of an
        # already-registered connection would just re-add the per-call
        # connection cost pooling is meant to remove. A WeakSet (rather than
        # an id()-keyed set) means a replaced/closed connection's slot is
        # never mistaken for the same identity if id() gets reused.
        self._registered_conns: "weakref.WeakSet" = weakref.WeakSet()

        self._ensure_schema()

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def embedding_model(self) -> str:
        return self._embedding_model

    def _raw_conn(self):
        return self._pool.connection()

    @contextmanager
    def _connect(self):
        """A connection with the pgvector numpy adapter registered.

        Only usable once the ``vector`` extension exists, so schema creation
        uses ``_raw_conn`` instead (chicken-and-egg on a fresh database).
        """
        with self._pool.connection() as conn:
            if conn not in self._registered_conns:
                register_vector(conn)
                self._registered_conns.add(conn)
            yield conn

    def _ensure_schema(self) -> None:
        with self._raw_conn() as conn:
            conn.execute(VECTOR_EXTENSION)
            conn.commit()

            exists = conn.execute("SELECT to_regclass('public.vectors')").fetchone()["to_regclass"]
            if exists is None:
                conn.execute(vectors_table(self._dimension))
                conn.commit()
                return

            current = self._existing_dimension(conn)
            if current == self._dimension:
                return

            count = conn.execute("SELECT COUNT(*) AS n FROM vectors").fetchone()["n"]
            if count > 0:
                raise DimensionMismatchError(
                    f"vectors table has dimension {current} with {count} row(s) stored, "
                    f"but this store is configured for dimension {self._dimension}. "
                    "Migrate or clear the table before switching embedding models."
                )

            # Empty table, different configured dimension (e.g. the embedding
            # model changed): widen/narrow the column in place instead of
            # silently reusing the wrong width.
            conn.execute(f"ALTER TABLE vectors ALTER COLUMN embedding TYPE vector({self._dimension})")
            conn.commit()

    @staticmethod
    def _existing_dimension(conn: psycopg.Connection) -> int | None:
        row = conn.execute(
            "SELECT format_type(a.atttypid, a.atttypmod) AS t FROM pg_attribute a "
            "WHERE a.attrelid = 'vectors'::regclass AND a.attname = 'embedding'"
        ).fetchone()
        if not row or not row["t"]:
            return None
        # format_type renders e.g. "vector(384)" or bare "vector" if untyped.
        text = row["t"]
        if "(" not in text:
            return None
        return int(text.split("(")[1].rstrip(")"))

    # Validation helpers
    def _validate_embeddings(self, embeddings: np.ndarray) -> np.ndarray:
        if not isinstance(embeddings, np.ndarray):
            raise InvalidEmbeddingError("Embeddings must be numpy.ndarray.")

        if embeddings.ndim != 2:
            raise InvalidEmbeddingError(
                "Embeddings must have shape (N, dimension)."
            )

        if embeddings.shape[1] != self._dimension:
            raise InvalidEmbeddingError(
                f"Expected dimension {self._dimension}, "
                f"received {embeddings.shape[1]}."
            )

        embeddings = embeddings.astype(np.float32)
        return _l2_normalize(embeddings)

    def _validate_ids(self, ids: np.ndarray, count: int) -> np.ndarray:
        if not isinstance(ids, np.ndarray):
            raise InvalidEmbeddingError("IDs must be numpy.ndarray.")

        ids = ids.astype(np.int64)

        if ids.ndim != 1:
            raise InvalidEmbeddingError("IDs must be one-dimensional.")

        if len(ids) != count:
            raise InvalidEmbeddingError(
                "Number of IDs must equal number of embeddings."
            )

        return ids

    def save(self) -> None:
        """No-op: every write already commits immediately to PostgreSQL."""

    def load(self) -> None:
        """No-op: there is no separate index file to load."""

    # CRUD Operations

    def add(self, ids: np.ndarray, embeddings: np.ndarray) -> None:
        """
        Add embeddings to the store.

        Raises ``DuplicateVectorError`` if any of the provided IDs already
        exist. Callers must remove existing vectors before re-adding (e.g.,
        during a re-index operation).
        """
        embeddings = self._validate_embeddings(embeddings)
        ids = self._validate_ids(ids, len(embeddings))
        id_list = [int(i) for i in ids]

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT vector_id FROM vectors WHERE vector_id = ANY(%s)",
                (id_list,),
            ).fetchall()
            if existing:
                duplicates = [row["vector_id"] for row in existing]
                raise DuplicateVectorError(
                    f"Duplicate vector IDs detected: {duplicates}. "
                    "Remove existing vectors before re-adding."
                )

            try:
                with conn.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO vectors (vector_id, embedding) VALUES (%s, %s)",
                        list(zip(id_list, embeddings)),
                    )
                conn.commit()
            except psycopg.errors.UniqueViolation as exc:
                # The SELECT above is not atomic with this INSERT, so a
                # concurrent add() of an overlapping id can still slip past
                # the check; surface the same documented exception either way.
                conn.rollback()
                raise DuplicateVectorError(
                    f"Duplicate vector ID detected during insert: {exc}"
                ) from exc

        logger.info("Added %d embeddings. Total vectors=%d", len(ids), self.size)

    def search(
        self, query_embedding: np.ndarray, top_k: int = 5, allowed_ids: set[int] | None = None
    ) -> tuple[np.ndarray, np.ndarray]:
        """
        Search for the nearest neighbours of ``query_embedding``.

        Parameters
        ----------
        query_embedding:
            A 1-D or 2-D float array. If 2-D it is flattened.
        top_k:
            Maximum number of results to return.
        allowed_ids:
            When given, restricts the search to only these vector ids -- a
            WHERE clause ahead of the ORDER BY, so a narrow scope (e.g. a
            chat attached to one file) never gets starved by unfiltered
            candidates crowding out the LIMIT before filtering. None means
            unfiltered.

        Returns
        -------
        ids : np.ndarray
            1-D array of matched chunk IDs.
        scores : np.ndarray
            Corresponding cosine similarity scores in range [-1, 1].

        Raises
        ------
        EmptyIndexError
            If the store contains no vectors, or ``allowed_ids`` matched none.
        ValueError
            If ``top_k`` is not positive.
        InvalidEmbeddingError
            If the query dimension does not match the configured dimension.
        """
        if top_k <= 0:
            raise ValueError("top_k must be greater than zero.")

        query = np.asarray(query_embedding, dtype=np.float32).reshape(-1)
        if query.shape[0] != self._dimension:
            raise InvalidEmbeddingError(
                f"Expected dimension {self._dimension}, "
                f"received {query.shape[0]}."
            )
        query = _l2_normalize(query.reshape(1, -1))[0]

        with self._connect() as conn:
            if allowed_ids is not None:
                rows = conn.execute(
                    "SELECT vector_id, 1 - (embedding <=> %s) AS score FROM vectors "
                    "WHERE vector_id = ANY(%s) ORDER BY embedding <=> %s LIMIT %s",
                    (query, [int(i) for i in allowed_ids], query, top_k),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT vector_id, 1 - (embedding <=> %s) AS score FROM vectors "
                    "ORDER BY embedding <=> %s LIMIT %s",
                    (query, query, top_k),
                ).fetchall()

        if not rows:
            raise EmptyIndexError("Cannot search an empty vector store.")

        result_ids = np.array([row["vector_id"] for row in rows], dtype=np.int64)
        result_scores = np.array([row["score"] for row in rows], dtype=np.float32)

        logger.debug(
            "Search completed: requested top_k=%d, returned=%d results.",
            top_k,
            len(result_ids),
        )

        return result_ids, result_scores

    def remove(self, ids: np.ndarray) -> None:
        """Remove vectors by IDs."""
        ids = np.asarray(ids, dtype=np.int64)
        with self._connect() as conn:
            conn.execute("DELETE FROM vectors WHERE vector_id = ANY(%s)", ([int(i) for i in ids],))
            conn.commit()
        logger.info("Removed %d vectors.", len(ids))

    def clear(self) -> None:
        """Delete all vectors."""
        with self._connect() as conn:
            conn.execute("DELETE FROM vectors")
            conn.commit()
        logger.warning("Vector store cleared.")


    # Statistics & Introspection

    @property
    def size(self) -> int:
        """Number of vectors currently stored."""
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM vectors").fetchone()
        return row["n"] if row else 0

    def is_empty(self) -> bool:
        """Return True if the store contains no vectors."""
        return self.size == 0

    def health_check(self) -> dict[str, Any]:
        """Return a real health status dictionary."""
        try:
            n = self.size
        except Exception as exc:
            return {
                "status": "unhealthy",
                "reason": str(exc),
            }

        return {
            "status": "healthy",
            "vectors": n,
            "dimension": self._dimension,
            "embedding_model": self._embedding_model,
            "metric": "cosine",
        }

    def stats(self) -> dict[str, Any]:
        """Return runtime statistics."""
        return {
            "vectors": self.size,
            "dimension": self._dimension,
            "metric": "Cosine (pgvector <=> on L2-normalised vectors)",
            "embedding_model": self._embedding_model,
        }


    # Python helpers

    def __len__(self) -> int:
        return self.size

    def __contains__(self, vector_id: int) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM vectors WHERE vector_id = %s", (int(vector_id),)
            ).fetchone()
        return row is not None

    def __repr__(self) -> str:
        return (
            f"PgVectorStore("
            f"vectors={self.size}, "
            f"dimension={self._dimension}, "
            f"model='{self._embedding_model}')"
        )


def _l2_normalize(matrix: np.ndarray) -> np.ndarray:
    """Row-wise L2 normalisation; zero vectors are left unchanged."""
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms
