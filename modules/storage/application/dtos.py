from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

import numpy as np

from modules.storage.domain.entities import (
    Chunk,
    FileMetadata,
)


@dataclass(slots=True)
class IndexingResult:
    """
    Represents the complete output of the indexing pipeline.

    This object is passed from the indexing workers to the StorageService.

    Invariants (enforced at construction via ``__post_init__``)
    ----------------------------------------------------------
    - ``embeddings`` must be a 2-D float array.
    - ``chunk_ids`` length must equal ``len(embeddings)``.
    - ``chunks`` length must equal ``len(embeddings)``.
    - ``embeddings.shape[1]`` must equal ``vector_dimension``.

    Failing early at construction prevents invalid state from propagating
    across the pipeline and making the failure harder to diagnose.
    """

    file: FileMetadata

    chunks: Sequence[Chunk] = field(default_factory=list)

    chunk_ids: np.ndarray = field(default_factory=lambda: np.array([], dtype=np.int64))

    embeddings: np.ndarray = field(default_factory=lambda: np.empty((0, 0), dtype=np.float32))

    embedding_model: str = ""

    vector_dimension: int = 0

    def __post_init__(self) -> None:
        """Validate state eagerly at construction time."""
        self._validate()

    def _validate(self) -> None:
        if not isinstance(self.embeddings, np.ndarray):
            raise TypeError("embeddings must be a numpy.ndarray.")

        if not isinstance(self.chunk_ids, np.ndarray):
            raise TypeError("chunk_ids must be a numpy.ndarray.")

        # Allow empty results (e.g., a file with no extractable text)
        # only if all three collections are consistently empty.
        if len(self.embeddings) == 0 and len(self.chunk_ids) == 0 and len(self.chunks) == 0:
            return

        if self.embeddings.ndim != 2:
            raise ValueError(
                f"Embeddings must be a 2-D array, got ndim={self.embeddings.ndim}."
            )

        if self.embeddings.shape[1] != self.vector_dimension:
            raise ValueError(
                f"Embedding dimension mismatch: "
                f"shape says {self.embeddings.shape[1]}, "
                f"vector_dimension says {self.vector_dimension}."
            )

        if len(self.chunk_ids) != len(self.embeddings):
            raise ValueError(
                f"chunk_ids length ({len(self.chunk_ids)}) must equal "
                f"embeddings length ({len(self.embeddings)})."
            )

        if len(self.chunks) != len(self.embeddings):
            raise ValueError(
                f"chunks length ({len(self.chunks)}) must equal "
                f"embeddings length ({len(self.embeddings)})."
            )

    # Keep a public validate() method for backward-compatibility with any
    # callers that invoke it explicitly (e.g., UnitOfWork guard).
    def validate(self) -> None:
        """Re-run all invariant checks. Useful as an explicit guard at trust boundaries."""
        self._validate()