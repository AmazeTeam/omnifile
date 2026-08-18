"""Generation (LLM answering) runtime configuration."""
from __future__ import annotations

from dataclasses import dataclass, field

from omnifile.config.groq_keys import load_groq_api_keys


@dataclass
class GenerationConfig:
    """Tunables for the answering layer.

    Groq and Ollama both speak the OpenAI-compatible chat-completions API, so
    switching between them is a change of ``base_url`` + ``model`` + keys, not
    a new adapter. Defaults target Groq; see ``for_ollama`` for the local
    preset.
    """

    # OpenAI-compatible endpoint. Groq: https://api.groq.com/openai/v1
    base_url: str = "https://api.groq.com/openai/v1"
    # Was "llama-3.3-70b-versatile", which Groq has since decommissioned: every
    # call returned 404 model_not_found, so Ask fell back to an error and
    # Organization silently fell back to grouping by file extension. Verified
    # against the live /models list before changing.
    model: str = "openai/gpt-oss-120b"

    # No key in source. Read from GROQ_API_KEYS (comma-separated) -- the same
    # single source every Groq-backed stage rotates across, see
    # config/groq_keys.py. Ollama needs no real key but the OpenAI client
    # requires a non-empty string, so a placeholder is used there.
    api_keys: list[str] = field(default_factory=load_groq_api_keys)

    max_tokens: int = 1024
    temperature: float = 0.2
    stream: bool = False

    # Context budget (tokens) the ContextBuilder packs retrieved chunks into.
    # Kept below the model's true window to leave room for the prompt + answer.
    max_context_tokens: int = 6000

    # How many prior messages (both sides of an exchange count separately) from
    # the same chat AnswerService folds into the prompt as conversation memory.
    # 10 = 5 question/answer exchanges -- comfortably covers "what did we say
    # a few turns ago" with margin. Deliberately message-count-based, not
    # token-budgeted against ContextBuilder's own budget: a fully unified
    # context+history token budget is real added complexity for a problem
    # this fixed, small window doesn't hit in practice.
    history_window: int = 10

    @classmethod
    def for_ollama(
        cls,
        model: str = "llama3.1",
        base_url: str = "http://localhost:11434/v1",
    ) -> "GenerationConfig":
        """Local preset: a running Ollama server, no real API key required."""
        return cls(base_url=base_url, model=model, api_keys=["ollama"])
