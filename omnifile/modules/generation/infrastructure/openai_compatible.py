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

import json
import logging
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
    ToolCall,
    ToolDefinition,
)

if TYPE_CHECKING:
    from omnifile.config.generation import GenerationConfig

logger = logging.getLogger(__name__)


def _render_content(blocks: list[ContentBlock]) -> str:
    """Flatten content blocks to the plain text an OpenAI chat message expects.

    Stage 1 is text-only, so this concatenates TextContent. When image blocks
    arrive, this is one of the few places that changes -- it would emit the
    OpenAI list-of-parts content shape instead of a bare string.
    """
    parts = [block.text for block in blocks if isinstance(block, TextContent)]
    return "\n\n".join(parts)


def _to_openai_messages(messages: list[Message]) -> list[dict]:
    out: list[dict] = []
    for msg in messages:
        entry: dict = {"role": msg.role.value, "content": _render_content(msg.content)}
        if msg.tool_calls:
            # An assistant turn being replayed that itself requested tool
            # calls -- the OpenAI API requires the original call shape back
            # verbatim (id/name/arguments-as-JSON-string) alongside the
            # following tool result messages, or it rejects the request.
            entry["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(call.arguments),
                    },
                }
                for call in msg.tool_calls
            ]
        if msg.tool_call_id is not None:
            entry["tool_call_id"] = msg.tool_call_id
        out.append(entry)
    return out


def _to_openai_tools(tools: list[ToolDefinition]) -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
            },
        }
        for tool in tools
    ]


def _parse_tool_calls(message) -> list[ToolCall]:
    raw = getattr(message, "tool_calls", None) or []
    calls: list[ToolCall] = []
    for call in raw:
        try:
            arguments = json.loads(call.function.arguments or "{}")
        except (TypeError, ValueError):
            # A model emitting non-JSON arguments is a real, observed failure
            # mode (see Organization's propose_scheme parsing) -- degrade to
            # empty args rather than raising, so one malformed call doesn't
            # crash the whole turn; the tool itself will reject bad input.
            logger.warning(
                "Tool call %s returned non-JSON arguments: %r",
                getattr(call.function, "name", "?"), call.function.arguments,
            )
            arguments = {}
        calls.append(ToolCall(id=call.id, name=call.function.name, arguments=arguments))
    return calls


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
        # Text only, no images -- revisit per-model when a multimodal model is
        # configured. Tool support reflects the operator's configuration
        # (GenerationConfig.supports_tools), not a hardcoded constant: Groq's
        # OSS model families handle OpenAI-compatible function calling, many
        # small local Ollama models do not.
        return LLMCapabilities(
            max_context=self._config.max_context_tokens,
            supports_streaming=True,
            supports_images=False,
            supports_tools=self._config.supports_tools,
        )

    def generate(
        self, messages: list[Message], tools: list[ToolDefinition] | None = None
    ) -> Answer:
        client = self._clients.next()
        kwargs: dict = {
            "model": self._config.model,
            "messages": _to_openai_messages(messages),
            "max_tokens": self._config.max_tokens,
            "temperature": self._config.temperature,
        }
        if tools:
            kwargs["tools"] = _to_openai_tools(tools)
            kwargs["tool_choice"] = "auto"
        response = client.chat.completions.create(**kwargs)
        choice = response.choices[0]
        usage = response.usage
        return Answer(
            text=choice.message.content or "",
            finish_reason=choice.finish_reason,
            prompt_tokens=getattr(usage, "prompt_tokens", None),
            completion_tokens=getattr(usage, "completion_tokens", None),
            tool_calls=_parse_tool_calls(choice.message),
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
