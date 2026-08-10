"""OpenAI-compatible chat adapter.

One adapter for every provider that speaks the OpenAI chat-completions API --
Groq and Ollama both do -- so choosing between them is a GenerationConfig change
(base_url + model + keys), not new code. Uses the ``openai`` SDK with a
configurable ``base_url``.

Multiple API keys: same GROQ_API_KEYS source and round-robin rotation the VLM
stage uses (see config/groq_keys.py, modules/shared/key_rotation.py) -- one
key configured degenerates to always using it.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Iterator

from omnifile.config.groq_keys import resolve_or_placeholder
from omnifile.modules.generation.contracts.llm_client import LLMClient
from omnifile.modules.shared.key_rotation import KeyRotator
from omnifile.modules.shared.schemas import (
    Answer,
    ContentBlock,
    Delta,
    LLMCapabilities,
    Message,
    TextContent,
)

if TYPE_CHECKING:
    from omnifile.config.generation import GenerationConfig


def _render_content(blocks: list[ContentBlock]) -> str:
    """Flatten content blocks to the plain text an OpenAI chat message expects.

    Stage 1 is text-only, so this concatenates TextContent. When image blocks
    arrive, this is one of the few places that changes -- it would emit the
    OpenAI list-of-parts content shape instead of a bare string.
    """
    parts = [block.text for block in blocks if isinstance(block, TextContent)]
    return "\n\n".join(parts)


def _to_openai_messages(messages: list[Message]) -> list[dict]:
    return [
        {"role": msg.role.value, "content": _render_content(msg.content)}
        for msg in messages
    ]


class OpenAICompatibleClient(LLMClient):
    """Talks to any OpenAI-compatible endpoint (Groq, Ollama, ...)."""

    def __init__(self, config: "GenerationConfig") -> None:
        # Imported lazily so the package is only required when this adapter is
        # actually constructed (tests use a fake client and need neither).
        from openai import OpenAI

        self._config = config
        keys = resolve_or_placeholder(config.api_keys)
        # One real OpenAI client per key (same base_url), rotated by
        # KeyRotator -- mirrors openai_vlm.py's vision client.
        self._clients = KeyRotator(
            [OpenAI(base_url=config.base_url, api_key=key) for key in keys]
        )

    @property
    def capabilities(self) -> LLMCapabilities:
        # Conservative for the open text models Groq/Ollama serve: text only, no
        # tools. Revisit per-model when a multimodal model is configured.
        return LLMCapabilities(
            max_context=self._config.max_context_tokens,
            supports_streaming=True,
            supports_images=False,
            supports_tools=False,
        )

    def generate(self, messages: list[Message]) -> Answer:
        client = self._clients.next()
        response = client.chat.completions.create(
            model=self._config.model,
            messages=_to_openai_messages(messages),
            max_tokens=self._config.max_tokens,
            temperature=self._config.temperature,
        )
        choice = response.choices[0]
        usage = response.usage
        return Answer(
            text=choice.message.content or "",
            finish_reason=choice.finish_reason,
            prompt_tokens=getattr(usage, "prompt_tokens", None),
            completion_tokens=getattr(usage, "completion_tokens", None),
        )

    def stream(self, messages: list[Message]) -> Iterator[Delta]:
        client = self._clients.next()
        stream = client.chat.completions.create(
            model=self._config.model,
            messages=_to_openai_messages(messages),
            max_tokens=self._config.max_tokens,
            temperature=self._config.temperature,
            stream=True,
        )
        for event in stream:
            if not event.choices:
                continue
            piece = event.choices[0].delta.content
            if piece:
                yield Delta(text=piece)
