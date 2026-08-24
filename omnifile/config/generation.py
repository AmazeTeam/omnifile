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
    # llama-3.3-70b-versatile was retired from Groq's production catalog
    # (calls started 404ing with model_not_found) -- openai/gpt-oss-20b is
    # Groq's current default-tier production text model. See
    # docs/CHANGELOG.md, "Groq default LLM model retired (404 on
    # llama-3.3-70b-versatile)".
    #
    # Note for anyone reading the Organization hardening numbers: those were
    # measured against gpt-oss-120b. Both are reasoning models, so the finding
    # that matters -- chain-of-thought consuming a 1024-token output budget
    # before any JSON is emitted -- applies to this one too, which is why
    # Organization now sets its own output budget rather than sharing this
    # config's max_tokens.
    model: str = "openai/gpt-oss-20b"

    # No key in source. Read from GROQ_API_KEYS (comma-separated) -- the same
    # single source every Groq-backed stage rotates across, see
    # config/groq_keys.py. Ollama needs no real key but the OpenAI client
    # requires a non-empty string, so a placeholder is used there.
    api_keys: list[str] = field(default_factory=load_groq_api_keys)

    max_tokens: int = 1024
    temperature: float = 0.2
    stream: bool = False

    # Whether the configured model handles OpenAI-compatible function calling
    # reliably. Not a runtime capability probe (that would cost a live call and
    # providers don't expose it cleanly) -- a config value the operator sets
    # for their chosen model. True for the Groq default (openai/gpt-oss-20b,
    # a tool-calling-capable OSS model family); many small local Ollama models
    # do not handle it well, so ``for_ollama`` defaults this off and the chat
    # agent falls back to always-search behaviour for those (see
    # docs/agentic/chat_agent_plan.md §6).
    supports_tools: bool = True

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
        return cls(
            base_url=base_url, model=model, api_keys=["ollama"], supports_tools=False
        )
