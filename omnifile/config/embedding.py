"""Text-embedding runtime configuration.

Mirrors GenerationConfig/ImageAnalysisConfig's shape (provider + model +
base_url, a for_ollama() local preset) even though the embedding port isn't
OpenAI-chat-shaped -- keeping the same dataclass silhouette across all three
roles is what makes Settings/settings_storage able to treat them uniformly.

Provider is "local" (sentence-transformers, in-process, the long-standing
default) or "ollama" (a locally-served embedding model via Ollama's own
/api/embed, not the OpenAI-compatible /v1 surface -- Ollama's embeddings
endpoint predates and is separate from its OpenAI-compatibility layer).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Provider = Literal["local", "ollama"]


@dataclass
class EmbeddingConfig:
    provider: Provider = "local"

    # Meaning depends on provider: a sentence-transformers model id for
    # "local", an Ollama model tag for "ollama".
    model: str = "sentence-transformers/all-MiniLM-L6-v2"

    # Ollama's native API root (no /v1 suffix -- that's the separate
    # OpenAI-compatibility surface GenerationConfig/ImageAnalysisConfig use).
    ollama_base_url: str = "http://localhost:11434"

    request_timeout_s: float = 60.0

    @classmethod
    def for_ollama(
        cls,
        model: str = "nomic-embed-text",
        ollama_base_url: str = "http://localhost:11434",
    ) -> "EmbeddingConfig":
        """Local preset: a running Ollama server serving an embedding model."""
        return cls(provider="ollama", model=model, ollama_base_url=ollama_base_url)
