"""OllamaModelClient against a scripted HTTP transport -- see
test_ollama_embedding.py's module docstring for why MockTransport rather than
a real server."""
from __future__ import annotations

import httpx
import pytest

from omnifile.modules.model_management.contracts.model_registry import (
    ModelRegistryError,
    PullProgress,
)
from omnifile.modules.model_management.infrastructure.ollama_model_client import (
    OllamaModelClient,
    names_match,
)


def _client_with_transport(transport: httpx.MockTransport) -> OllamaModelClient:
    client = OllamaModelClient()
    client._client = httpx.Client(base_url=client.base_url, transport=transport)
    return client


def test_list_installed_parses_tags_response():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "llama3.1:latest",
                        "size": 4700000000,
                        "digest": "sha256:abc",
                        "modified_at": "2026-01-01T00:00:00Z",
                    }
                ]
            },
        )

    client = _client_with_transport(httpx.MockTransport(handler))
    installed = client.list_installed()
    assert len(installed) == 1
    assert installed[0].name == "llama3.1:latest"
    assert installed[0].size_bytes == 4700000000


def test_list_installed_unreachable_raises_registry_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = _client_with_transport(httpx.MockTransport(handler))
    with pytest.raises(ModelRegistryError, match="isn't reachable"):
        client.list_installed()


def test_model_exists_matches_untagged_name():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": [{"name": "llama3.1:latest", "size": 1, "digest": "d"}]})

    client = _client_with_transport(httpx.MockTransport(handler))
    assert client.model_exists("llama3.1") is True
    assert client.model_exists("mistral") is False


@pytest.mark.parametrize(
    "installed,wanted,expected",
    [
        ("llama3.1:latest", "llama3.1", True),
        ("llama3.1", "llama3.1:latest", True),
        ("llama3.1", "llama3.1", True),
        ("llama3.1", "llama3.2", False),
    ],
)
def test_names_match(installed, wanted, expected):
    assert names_match(installed, wanted) is expected


def test_pull_streams_progress_and_calls_on_progress_per_line():
    lines = [
        b'{"status":"pulling manifest"}\n',
        b'{"status":"downloading","completed":50,"total":100}\n',
        b'{"status":"success"}\n',
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/pull"
        return httpx.Response(200, stream=httpx.ByteStream(b"".join(lines)))

    client = _client_with_transport(httpx.MockTransport(handler))
    seen: list[PullProgress] = []
    client.pull("llama3.1", on_progress=seen.append)

    assert [p.status for p in seen] == ["pulling manifest", "downloading", "success"]
    assert seen[1].completed_bytes == 50
    assert seen[1].total_bytes == 100
    assert seen[1].fraction == 0.5
    assert seen[-1].done is True


def test_pull_error_line_raises_and_reports_via_on_progress():
    lines = [b'{"error":"model not found"}\n']

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=httpx.ByteStream(b"".join(lines)))

    client = _client_with_transport(httpx.MockTransport(handler))
    seen: list[PullProgress] = []
    with pytest.raises(ModelRegistryError, match="model not found"):
        client.pull("nonexistent-model", on_progress=seen.append)

    assert seen[-1].error == "model not found"
    assert seen[-1].done is True
