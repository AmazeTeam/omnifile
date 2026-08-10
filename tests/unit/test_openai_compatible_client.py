"""OpenAICompatibleClient: round-robins generate()/stream() calls across every
key in GenerationConfig.api_keys, mirroring the VLM client's rotation. No
network -- the rotator's real OpenAI clients are swapped for fakes."""
from __future__ import annotations

from omnifile.config.generation import GenerationConfig
from omnifile.modules.generation.infrastructure.openai_compatible import (
    OpenAICompatibleClient,
)
from omnifile.modules.shared.key_rotation import KeyRotator
from omnifile.modules.shared.schemas import Message, Role, TextContent


class _FakeCompletionResponse:
    def __init__(self, text: str):
        self.choices = [
            type("Choice", (), {
                "message": type("Msg", (), {"content": text}),
                "finish_reason": "stop",
            })()
        ]
        self.usage = None


class _FakeChatCompletions:
    def __init__(self, label: str):
        self.label = label
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        return _FakeCompletionResponse(self.label)


class _FakeOpenAIClient:
    def __init__(self, label: str):
        self.chat = type("Chat", (), {"completions": _FakeChatCompletions(label)})()


def _client_with_fake_backend(labels: list[str]) -> tuple[OpenAICompatibleClient, list]:
    """Real OpenAICompatibleClient, but with its rotator swapped for fake
    OpenAI-shaped clients -- no network, no real API keys needed."""
    config = GenerationConfig(api_keys=["k1", "k2"])
    client = OpenAICompatibleClient(config)
    fakes = [_FakeOpenAIClient(label) for label in labels]
    client._clients = KeyRotator(fakes)
    return client, fakes


def _message() -> list[Message]:
    return [Message(role=Role.USER, content=[TextContent(text="hi")])]


def test_generate_rotates_across_configured_keys():
    client, fakes = _client_with_fake_backend(["a", "b"])
    answers = [client.generate(_message()).text for _ in range(4)]
    assert answers == ["a", "b", "a", "b"]


def test_single_key_always_uses_it():
    client, fakes = _client_with_fake_backend(["only"])
    answers = [client.generate(_message()).text for _ in range(3)]
    assert answers == ["only", "only", "only"]
