"""Generation (LLM answering) runtime configuration."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass
class GenerationConfig:
    """Tunables for the answering layer.

    Groq and Ollama both speak the OpenAI-compatible chat-completions API, so
    switching between them is a change of ``base_url`` + ``model`` + key, not a
    new adapter. Defaults target Groq; see ``for_ollama`` for the local preset.
    """

    # OpenAI-compatible endpoint. Groq: https://api.groq.com/openai/v1
    base_url: str = "https://api.groq.com/openai/v1"
    model: str = "llama-3.3-70b-versatile"

    # No key in source. Groq reads GROQ_API_KEY; Ollama needs no real key but the
    # OpenAI client requires a non-empty string, so a placeholder is used there.
    api_key: str | None = field(default_factory=lambda: os.environ.get("GROQ_API_KEY"))

    max_tokens: int = 1024
    temperature: float = 0.2
    stream: bool = False

    # Context budget (tokens) the ContextBuilder packs retrieved chunks into.
    # Kept below the model's true window to leave room for the prompt + answer.
    max_context_tokens: int = 6000

    @classmethod
    def for_ollama(
        cls,
        model: str = "llama3.1",
        base_url: str = "http://localhost:11434/v1",
    ) -> "GenerationConfig":
        """Local preset: a running Ollama server, no real API key required."""
        return cls(base_url=base_url, model=model, api_key="ollama")
