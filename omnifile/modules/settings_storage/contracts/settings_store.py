"""Port for persisting the user's provider/model choices (LLM/VLM/embedding)
across restarts. Before this existed, GenerationConfig/ImageAnalysisConfig/
EmbeddingConfig were rebuilt from hardcoded dataclass defaults every process
start -- a Settings change survived only until the backend next restarted.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional


@dataclass
class PersistedSettings:
    llm_provider: str = "groq"
    llm_model: Optional[str] = None
    llm_base_url: Optional[str] = None
    llm_temperature: Optional[float] = None
    llm_max_tokens: Optional[int] = None
    llm_context_tokens: Optional[int] = None

    vlm_provider: str = "groq"
    vlm_model: Optional[str] = None
    vlm_base_url: Optional[str] = None

    embedding_provider: str = "local"
    embedding_model: Optional[str] = None

    ollama_base_url: str = "http://localhost:11434"

    default_top_k: Optional[int] = None


class ISettingsStore(ABC):
    """Responsibility: hold exactly one PersistedSettings, durably.

    Concrete no-op-friendly by design (see PostgresSettingsStore): a caller
    that never persists (e.g. a test building configs directly) never needs
    this port at all -- it's only reached from apps/api/main.py and the
    /settings routes, never from the indexing pipeline itself.
    """

    @abstractmethod
    def load(self) -> Optional[PersistedSettings]:
        """The current persisted settings, or None if nothing has been saved
        yet (a fresh install -- callers fall back to dataclass defaults)."""

    @abstractmethod
    def save(self, settings: PersistedSettings) -> None:
        """Persist ``settings`` as the current (and only) settings row."""
