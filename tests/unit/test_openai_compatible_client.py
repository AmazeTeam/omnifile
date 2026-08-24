"""OpenAICompatibleClient: round-robins generate()/stream() calls across every
key in GenerationConfig.api_keys, mirroring the VLM client's rotation. No
network -- the rotator's real OpenAI clients are swapped for fakes."""
from __future__ import annotations

from omnifile.config.generation import GenerationConfig
from omnifile.modules.generation.infrastructure.openai_compatible import (
    OpenAICompatibleClient,
)
from omnifile.modules.shared.key_rotation import KeyRotator
from omnifile.modules.shared.schemas import (
    Message,
    Role,
    TextContent,
    ToolCall,
    ToolDefinition,
)


class _FakeCompletionResponse:
    def __init__(self, text: str, tool_calls=None):
        self.choices = [
            type("Choice", (), {
                "message": type("Msg", (), {"content": text, "tool_calls": tool_calls}),
                "finish_reason": "stop",
            })()
        ]
        self.usage = None


class _FakeToolCallFunction:
    def __init__(self, name: str, arguments: str):
        self.name = name
        self.arguments = arguments


class _FakeToolCall:
    def __init__(self, id: str, name: str, arguments: str):
        self.id = id
        self.function = _FakeToolCallFunction(name, arguments)


class _FakeChatCompletions:
    def __init__(self, label: str, tool_calls=None):
        self.label = label
        self.tool_calls = tool_calls
        self.calls = 0
        self.last_kwargs: dict | None = None

    def create(self, **kwargs):
        self.calls += 1
        self.last_kwargs = kwargs
        return _FakeCompletionResponse(self.label, tool_calls=self.tool_calls)


class _FakeOpenAIClient:
    def __init__(self, label: str, tool_calls=None):
        self.chat = type(
            "Chat", (), {"completions": _FakeChatCompletions(label, tool_calls)}
        )()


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


def _tool() -> ToolDefinition:
    return ToolDefinition(
        name="search",
        description="Search the user's documents.",
        parameters={"type": "object", "properties": {"query": {"type": "string"}}},
    )


def test_generate_without_tools_sends_no_tools_kwarg():
    config = GenerationConfig(api_keys=["k1"])
    client = OpenAICompatibleClient(config)
    fake = _FakeOpenAIClient("hi")
    client._clients = KeyRotator([fake])

    client.generate(_message())

    assert "tools" not in fake.chat.completions.last_kwargs
    assert "tool_choice" not in fake.chat.completions.last_kwargs


def test_generate_with_tools_sends_openai_shaped_tool_defs():
    config = GenerationConfig(api_keys=["k1"])
    client = OpenAICompatibleClient(config)
    fake = _FakeOpenAIClient("hi")
    client._clients = KeyRotator([fake])

    client.generate(_message(), tools=[_tool()])

    sent = fake.chat.completions.last_kwargs["tools"]
    assert sent == [{
        "type": "function",
        "function": {
            "name": "search",
            "description": "Search the user's documents.",
            "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
        },
    }]
    assert fake.chat.completions.last_kwargs["tool_choice"] == "auto"


def test_generate_parses_tool_calls_from_the_response():
    config = GenerationConfig(api_keys=["k1"])
    client = OpenAICompatibleClient(config)
    raw_call = _FakeToolCall("call_1", "search", '{"query": "invoices"}')
    fake = _FakeOpenAIClient("", tool_calls=[raw_call])
    client._clients = KeyRotator([fake])

    answer = client.generate(_message(), tools=[_tool()])

    assert answer.tool_calls == [
        ToolCall(id="call_1", name="search", arguments={"query": "invoices"})
    ]


def test_generate_degrades_malformed_tool_call_arguments_to_empty_dict():
    config = GenerationConfig(api_keys=["k1"])
    client = OpenAICompatibleClient(config)
    raw_call = _FakeToolCall("call_1", "search", "not json")
    fake = _FakeOpenAIClient("", tool_calls=[raw_call])
    client._clients = KeyRotator([fake])

    answer = client.generate(_message(), tools=[_tool()])

    assert answer.tool_calls == [ToolCall(id="call_1", name="search", arguments={})]


def test_generate_with_no_tool_calls_returns_empty_list():
    client, fakes = _client_with_fake_backend(["hi"])
    answer = client.generate(_message())
    assert answer.tool_calls == []


def test_capabilities_reflects_config_supports_tools():
    on = OpenAICompatibleClient(GenerationConfig(api_keys=["k"], supports_tools=True))
    off = OpenAICompatibleClient(GenerationConfig(api_keys=["k"], supports_tools=False))
    assert on.capabilities.supports_tools is True
    assert off.capabilities.supports_tools is False


def test_replaying_an_assistant_tool_call_message_round_trips_to_openai_shape():
    """An assistant message carrying tool_calls (replayed history) must send
    the original call back verbatim, or a real OpenAI-compatible API rejects
    the request with the following tool result orphaned."""
    from omnifile.modules.generation.infrastructure.openai_compatible import (
        _to_openai_messages,
    )

    messages = [
        Message(role=Role.USER, content=[TextContent(text="organize my downloads")]),
        Message(
            role=Role.ASSISTANT,
            content=[],
            tool_calls=[ToolCall(id="call_1", name="propose_organization", arguments={"folder": "D:/Downloads"})],
        ),
        Message(
            role=Role.TOOL,
            content=[TextContent(text="Proposed 3 folders.")],
            tool_call_id="call_1",
        ),
    ]

    sent = _to_openai_messages(messages)

    assert sent[1]["tool_calls"] == [{
        "id": "call_1",
        "type": "function",
        "function": {"name": "propose_organization", "arguments": '{"folder": "D:/Downloads"}'},
    }]
    assert sent[2]["role"] == "tool"
    assert sent[2]["tool_call_id"] == "call_1"
    assert sent[2]["content"] == "Proposed 3 folders."
