"""OllamaEmbeddingService against a scripted HTTP transport -- no real
Ollama server, no network at all (httpx.MockTransport intercepts every
request at the transport layer, the same mechanism httpx itself uses for
tests). Proves both the happy path and that failures surface as the port's
own EmbeddingServiceError, not a raw httpx exception leaking through.
"""
from __future__ import annotations

import json

import httpx
import pytest

from omnifile.config.embedding import EmbeddingConfig
from omnifile.modules.embedding.contracts.embedding_service import EmbeddingServiceError
from omnifile.modules.embedding.infrastructure.ollama_embedding import OllamaEmbeddingService


def _service_with_transport(transport: httpx.MockTransport) -> OllamaEmbeddingService:
    config = EmbeddingConfig.for_ollama(model="nomic-embed-text")
    service = OllamaEmbeddingService(config)
    service._client = httpx.Client(base_url=config.ollama_base_url, transport=transport)
    return service


def test_embed_hits_api_embed_with_model_and_texts():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"embeddings": [[0.1, 0.2], [0.3, 0.4]]})

    service = _service_with_transport(httpx.MockTransport(handler))
    result = service.embed(
        [
            {"chunk_id": "c1", "text": "hello"},
            {"chunk_id": "c2", "text": "world"},
        ],
        "job1",
    )

    assert seen["url"] == "http://localhost:11434/api/embed"
    assert seen["body"] == {"model": "nomic-embed-text", "input": ["hello", "world"]}
    assert [r.vector for r in result] == [[0.1, 0.2], [0.3, 0.4]]
    assert [r.chunk_id for r in result] == ["c1", "c2"]
    assert all(r.job_id == "job1" for r in result)


def test_embed_empty_chunks_makes_no_request():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("should never be called for an empty chunk list")

    service = _service_with_transport(httpx.MockTransport(handler))
    assert service.embed([], "job1") == []


def test_embed_404_reports_model_not_installed():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "model not found"})

    service = _service_with_transport(httpx.MockTransport(handler))
    with pytest.raises(EmbeddingServiceError, match="isn't installed"):
        service.embed([{"chunk_id": "c1", "text": "hi"}], "job1")


def test_embed_connect_error_reports_server_unreachable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    service = _service_with_transport(httpx.MockTransport(handler))
    with pytest.raises(EmbeddingServiceError, match="isn't reachable"):
        service.embed([{"chunk_id": "c1", "text": "hi"}], "job1")


def test_probe_dimension_returns_vector_length():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"embeddings": [[0.1, 0.2, 0.3, 0.4]]})

    service = _service_with_transport(httpx.MockTransport(handler))
    assert service.probe_dimension() == 4
