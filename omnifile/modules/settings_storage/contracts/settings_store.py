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
    # The vector dimension the embedding_provider/embedding_model above were
    # last confirmed to produce, recorded whenever /settings/embedding
    # successfully applies a change (see apps/api/routes/settings.py). Lets
    # a later boot detect drift between this row and the live `vectors`
    # table's actual physical column width -- a real, confirmed failure mode:
    # main.py's dimension resolution otherwise trusts whichever the table
    # already is, silently building a mismatched embedder/vector_store pair
    # if the two ever disagree (e.g. a settings write that updated this row
    # without ever resizing the table). None for a row written before this
    # field existed, or an install that has never changed embedding settings
    # live -- boot falls back to today's trust-the-table behaviour then.
    embedding_dimension: Optional[int] = None

    ollama_base_url: str = "http://localhost:11434"

    default_top_k: Optional[int] = None

    # RetrievalConfig.search_mode's value ("dense"/"sparse"/"hybrid", see
    # SearchStrategy) and .use_reranker, persisted so a restart doesn't
    # revert a Settings choice back to the hardcoded default -- the same gap
    # default_top_k had (see main.py's retrieval_config construction) until
    # both were fixed together.
    search_mode: Optional[str] = None
    reranking_enabled: Optional[bool] = None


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
