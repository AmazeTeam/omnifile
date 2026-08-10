"""Composition root for the embedding layer.

Mirrors generation/application/factory.py's shape: one function picks the
concrete adapter for a config, so callers (apps/api/main.py, tests) never
import LocalEmbeddingService/OllamaEmbeddingService directly.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from omnifile.config.embedding import EmbeddingConfig
    from omnifile.modules.embedding.contracts.embedding_service import EmbeddingService


def build_embedder(config: "Optional[EmbeddingConfig]" = None) -> "EmbeddingService":
    from omnifile.config.embedding import EmbeddingConfig

    config = config or EmbeddingConfig()

    if config.provider == "ollama":
        from omnifile.modules.embedding.infrastructure.ollama_embedding import (
            OllamaEmbeddingService,
        )

        return OllamaEmbeddingService(config)

    from omnifile.modules.embedding.infrastructure.local_embedding import (
        LocalEmbeddingService,
    )

    return LocalEmbeddingService(config.model)
