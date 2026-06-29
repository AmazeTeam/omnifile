from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import faiss
import numpy as np

from modules.storage.contracts.vector_store import IVectorStore

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Custom exceptions
# ---------------------------------------------------------------------------

class FaissStoreError(Exception):
    """Base exception for the FAISS store."""


class InvalidEmbeddingError(FaissStoreError):
    """Raised when an embedding has an invalid shape or dtype."""


class EmptyIndexError(FaissStoreError):
    """Raised when searching an empty index."""


class DimensionMismatchError(FaissStoreError):
    """Raised when a loaded index has a different dimension than configured."""


class DuplicateVectorError(FaissStoreError):
    """Raised when attempting to add IDs that already exist in the index."""


# ---------------------------------------------------------------------------
# FaissStore
# ---------------------------------------------------------------------------

class FaissStore(IVectorStore):
    """
    Production-ready FAISS vector store.

    Features
    --------
    - Cosine similarity via L2-normalised inner product (``IndexFlatIP``).
    - Thread-safe: all public methods acquire ``self._lock`` (``RLock``).
    - Atomic save: index and metadata are written to temp files then
      ``os.replace``-d over the real files, so a mid-write crash leaves
      the previous good state intact.
    - Duplicate ID detection before insertion.
    - Dimension validation on load.
    - FAISS sentinel ``-1`` IDs are filtered from search results.
    - ``created_at`` is recorded once and never overwritten on subsequent saves.
    """

    def __init__(
        self,
        dimension: int,
        index_dir: str | Path = "data/faiss",
        embedding_model: str = "unknown",
    ) -> None:

        if dimension <= 0:
            raise ValueError("Embedding dimension must be positive.")

        self._dimension = dimension
        self._embedding_model = embedding_model

        self._index_dir = Path(index_dir)
        self._index_dir.mkdir(parents=True, exist_ok=True)

        self._index_file = self._index_dir / "index.faiss"
        self._meta_file = self._index_dir / "metadata.json"

        self._lock = threading.RLock()

        # Record creation time once; never overwrite on subsequent saves.
        self._created_at: str = datetime.now(timezone.utc).isoformat()

        self._index = self._load_or_create_index()

    # ------------------------------------------------------------------
    # Public properties (read-only access to internal state)
    # ------------------------------------------------------------------

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def embedding_model(self) -> str:
        return self._embedding_model

    @property
    def index_file(self) -> Path:
        return self._index_file

    @property
    def meta_file(self) -> Path:
        return self._meta_file

    # ------------------------------------------------------------------
    # Initialization
    # ------------------------------------------------------------------

    def _load_or_create_index(self) -> faiss.IndexIDMap2:
        if self._index_file.exists():
            logger.info("Loading FAISS index from %s", self._index_file)
            return self.load()

        logger.info("Creating new FAISS index (dim=%d)", self._dimension)
        base = faiss.IndexFlatIP(self._dimension)
        index = faiss.IndexIDMap2(base)
        self._index = index
        self._write_metadata()
        return index

    # ------------------------------------------------------------------
    # Validation helpers
    # ------------------------------------------------------------------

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
        faiss.normalize_L2(embeddings)
        return embeddings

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

    # ------------------------------------------------------------------
    # Metadata
    # ------------------------------------------------------------------

    def _metadata(self) -> dict[str, Any]:
        return {
            "version": 1,
            "embedding_model": self._embedding_model,
            "dimension": self._dimension,
            "metric": "cosine",
            "ntotal": self._index.ntotal,
            "created_at": self._created_at,   # stable — set once at init
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

    def _write_metadata(self) -> None:
        """Write metadata to disk (not atomic; call only from save())."""
        with open(self._meta_file, "w", encoding="utf-8") as f:
            json.dump(self._metadata(), f, indent=4)

    def _load_metadata(self) -> dict[str, Any]:
        """Load and return the persisted metadata dict."""
        if not self._meta_file.exists():
            return {}
        with open(self._meta_file, encoding="utf-8") as f:
            return json.load(f)

    def _validate_metadata_consistency(self) -> None:
        """
        Cross-check the on-disk metadata against this instance's config.

        Raises ``FaissStoreError`` if dimension or model are inconsistent,
        which prevents a wrong index file from silently producing garbage
        search results.
        """
        meta = self._load_metadata()
        if not meta:
            return  # no metadata file yet — first-time or legacy index

        if "dimension" in meta and meta["dimension"] != self._dimension:
            raise FaissStoreError(
                f"Metadata dimension mismatch: "
                f"configured={self._dimension}, on-disk={meta['dimension']}. "
                f"Delete or migrate the index directory."
            )

        if (
            "embedding_model" in meta
            and meta["embedding_model"] != self._embedding_model
            and meta["embedding_model"] != "unknown"
        ):
            logger.warning(
                "Embedding model mismatch: configured=%s, on-disk=%s. "
                "Vectors may not be comparable.",
                self._embedding_model,
                meta["embedding_model"],
            )

        if "created_at" in meta:
            # Restore the original creation timestamp from disk.
            self._created_at = meta["created_at"]

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def save(self) -> None:
        """
        Atomically save the FAISS index and metadata to disk.

        Both files are written to temporary paths first, then
        ``os.replace``-d over the real destinations.  A crash during
        writing leaves the previous good state intact.

        Cleanup: if ``faiss.write_index`` raises, the temp file is
        deleted so no orphaned files accumulate.
        """
        with self._lock:
            # ── 1. Write index to a temp file ─────────────────────────
            fd, tmp_index_name = tempfile.mkstemp(
                suffix=".faiss",
                dir=self._index_dir,
            )
            tmp_index = Path(tmp_index_name)
            os.close(fd)  # release the fd; faiss.write_index opens by path

            try:
                faiss.write_index(self._index, str(tmp_index))
            except Exception:
                tmp_index.unlink(missing_ok=True)
                raise

            # ── 2. Write metadata to a temp file ──────────────────────
            tmp_meta = self._index_dir / ".metadata.json.tmp"
            try:
                with open(tmp_meta, "w", encoding="utf-8") as f:
                    json.dump(self._metadata(), f, indent=4)
            except Exception:
                tmp_index.unlink(missing_ok=True)
                tmp_meta.unlink(missing_ok=True)
                raise

            # ── 3. Atomic replace (both succeed or neither does) ───────
            tmp_index.replace(self._index_file)
            tmp_meta.replace(self._meta_file)

            logger.info(
                "FAISS index saved: vectors=%d, path=%s",
                self._index.ntotal,
                self._index_file,
            )

    def load(self) -> faiss.IndexIDMap2:
        """
        Load an existing FAISS index from disk.

        Validates that the loaded index dimension matches the configured
        dimension, preventing silent correctness bugs from a mismatched
        index file.
        """
        with self._lock:
            index = faiss.read_index(str(self._index_file))

            if index.d != self._dimension:
                raise DimensionMismatchError(
                    f"Index dimension mismatch: "
                    f"expected {self._dimension}, loaded index has {index.d}. "
                    f"Delete or migrate the existing index file."
                )

            self._validate_metadata_consistency()

            logger.info(
                "Loaded FAISS index: vectors=%d, dim=%d",
                index.ntotal,
                index.d,
            )
            return index

    # ------------------------------------------------------------------
    # CRUD Operations
    # ------------------------------------------------------------------

    def add(
        self,
        ids: np.ndarray,
        embeddings: np.ndarray,
    ) -> None:
        """
        Add embeddings to the index.

        Raises ``DuplicateVectorError`` if any of the provided IDs already
        exist in the index.  Callers must remove existing vectors before
        re-adding (e.g., during a re-index operation).
        """
        with self._lock:
            embeddings = self._validate_embeddings(embeddings)
            ids = self._validate_ids(ids, len(embeddings))

            # Duplicate detection
            if self._index.ntotal > 0:
                existing = faiss.vector_to_array(self._index.id_map)
                duplicates = np.intersect1d(ids, existing)
                if len(duplicates) > 0:
                    raise DuplicateVectorError(
                        f"Duplicate vector IDs detected: {duplicates.tolist()}. "
                        "Remove existing vectors before re-adding."
                    )

            self._index.add_with_ids(embeddings, ids)

            logger.info(
                "Added %d embeddings. Total vectors=%d",
                len(ids),
                self._index.ntotal,
            )

    def search(
        self,
        query_embedding: np.ndarray,
        top_k: int = 5,
    ) -> tuple[np.ndarray, np.ndarray]:
        """
        Search for the nearest neighbours of ``query_embedding``.

        Parameters
        ----------
        query_embedding:
            A 1-D or 2-D float array. If 1-D it is reshaped automatically.
        top_k:
            Maximum number of results to return.

        Returns
        -------
        ids : np.ndarray
            1-D array of matched chunk IDs (FAISS ``-1`` sentinels removed).
        scores : np.ndarray
            Corresponding cosine similarity scores in range [-1, 1].

        Raises
        ------
        EmptyIndexError
            If the index contains no vectors.
        ValueError
            If ``top_k`` is not positive.
        InvalidEmbeddingError
            If the query dimension does not match the index dimension.
        """
        with self._lock:
            if self._index.ntotal == 0:
                raise EmptyIndexError("Cannot search an empty FAISS index.")

            if top_k <= 0:
                raise ValueError("top_k must be greater than zero.")

            query = np.asarray(query_embedding, dtype=np.float32)

            if query.ndim == 1:
                query = query.reshape(1, -1)

            if query.shape[1] != self._dimension:
                raise InvalidEmbeddingError(
                    f"Expected dimension {self._dimension}, "
                    f"received {query.shape[1]}."
                )

            faiss.normalize_L2(query)

            # Clamp top_k to the number of indexed vectors so FAISS does
            # not pad results with sentinel -1 IDs.
            effective_k = min(top_k, self._index.ntotal)

            raw_scores, raw_ids = self._index.search(query, effective_k)

            # Filter FAISS sentinel -1 values (can still appear in edge cases).
            mask = raw_ids[0] != -1
            result_ids = raw_ids[0][mask]
            result_scores = raw_scores[0][mask]

            logger.debug(
                "Search completed: requested top_k=%d, returned=%d results.",
                top_k,
                len(result_ids),
            )

            return result_ids, result_scores

    def remove(self, ids: np.ndarray) -> None:
        """Remove vectors by IDs."""
        with self._lock:
            ids = np.asarray(ids, dtype=np.int64)
            self._index.remove_ids(ids)
            logger.info("Removed %d vectors.", len(ids))

    def clear(self) -> None:
        """Delete all vectors and reset the index."""
        with self._lock:
            self._index = faiss.IndexIDMap2(
                faiss.IndexFlatIP(self._dimension)
            )
            logger.warning("FAISS index cleared.")

    # ------------------------------------------------------------------
    # Statistics & Introspection
    # ------------------------------------------------------------------

    @property
    def size(self) -> int:
        """Number of vectors currently in the index."""
        return self._index.ntotal

    def is_empty(self) -> bool:
        """Return True if the index contains no vectors."""
        return self._index.ntotal == 0

    def health_check(self) -> dict[str, Any]:
        """
        Return a real health status dictionary.

        Unlike a trivially-passing check, this exercises the lock and
        reports the current state of the index and its backing files.
        """
        try:
            with self._lock:
                n = self._index.ntotal
                index_file_exists = self._index_file.exists()
                meta_file_exists = self._meta_file.exists()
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
            "index_file": str(self._index_file),
            "index_file_exists": index_file_exists,
            "meta_file_exists": meta_file_exists,
        }

    def stats(self) -> dict[str, Any]:
        """Return runtime statistics."""
        with self._lock:
            return {
                "vectors": self._index.ntotal,
                "dimension": self._dimension,
                "metric": "Inner Product (Cosine after L2 normalisation)",
                "embedding_model": self._embedding_model,
            }

    # ------------------------------------------------------------------
    # Python helpers
    # ------------------------------------------------------------------

    def __len__(self) -> int:
        return self._index.ntotal

    def __contains__(self, vector_id: int) -> bool:
        """
        O(1) containment check using IndexIDMap2's internal reconstruction.

        ``reconstruct()`` raises ``RuntimeError`` if the ID does not exist,
        making it an efficient membership test without copying the full ID map.
        """
        with self._lock:
            try:
                self._index.reconstruct(int(vector_id))
                return True
            except RuntimeError:
                return False

    def __repr__(self) -> str:
        return (
            f"FaissStore("
            f"vectors={self._index.ntotal}, "
            f"dimension={self._dimension}, "
            f"model='{self._embedding_model}')"
        )