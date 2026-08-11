"""Real (no mocks) proof that OmniFile's Ollama path never reaches the
internet: runs an actual embed round-trip against a real local Ollama
server, with every non-local socket connect physically blocked.

Skipped entirely if Ollama isn't reachable, or if it's reachable but has no
model that can currently serve embeddings -- both are environment
preconditions this test can't fix, same posture as the METADATA_DATABASE_URL
skip used throughout this repo. See docs/DOCKER.md for the pull-models-then-
disconnect-networking manual runbook, which is the step that actually proves
"fully offline" the way a user would experience it (a socket patch in this
process can't prove the OS network stack itself is unreachable -- only a
real disconnect does).
"""
from __future__ import annotations

import httpx
import pytest

from omnifile.config.embedding import EmbeddingConfig
from omnifile.modules.embedding.contracts.embedding_service import EmbeddingServiceError
from omnifile.modules.embedding.infrastructure.ollama_embedding import OllamaEmbeddingService
from omnifile.modules.model_management.infrastructure.ollama_model_client import (
    OllamaModelClient,
)

OLLAMA_BASE_URL = "http://localhost:11434"


def _first_usable_embedding_model() -> str | None:
    """The first installed model that actually answers a real /api/embed
    call -- not just "listed in /api/tags", which turned out not to be the
    same thing on at least one real machine during development."""
    try:
        client = OllamaModelClient(OLLAMA_BASE_URL)
        installed = client.list_installed()
    except Exception:  # noqa: BLE001 - any failure here means "not usable"
        return None

    for model in installed:
        service = OllamaEmbeddingService(EmbeddingConfig.for_ollama(model=model.name))
        try:
            service.embed([{"chunk_id": "probe", "text": "probe"}], "probe")
            return model.name
        except EmbeddingServiceError:
            continue
    return None


_USABLE_MODEL = _first_usable_embedding_model()

pytestmark = pytest.mark.skipif(
    _USABLE_MODEL is None,
    reason=(
        "No local Ollama server with a working embedding model found. "
        "Start one (`docker compose --profile ollama up -d`) and pull a "
        "model that supports /api/embed (e.g. `ollama pull nomic-embed-text`) "
        "to exercise this test for real."
    ),
)


def test_ollama_embedding_round_trip_never_leaves_loopback(block_non_local_network):
    config = EmbeddingConfig.for_ollama(model=_USABLE_MODEL, ollama_base_url=OLLAMA_BASE_URL)
    service = OllamaEmbeddingService(config)

    result = service.embed(
        [{"chunk_id": "c1", "text": "OmniFile indexes documents on your own machine."}],
        "job1",
    )

    assert len(result) == 1
    assert len(result[0].vector) > 0
    assert result[0].job_id == "job1"


def test_ollama_model_client_list_never_leaves_loopback(block_non_local_network):
    client = OllamaModelClient(OLLAMA_BASE_URL)
    installed = client.list_installed()
    assert any(m.name == _USABLE_MODEL for m in installed)


def test_non_local_request_is_actually_blocked_by_the_fixture(block_non_local_network):
    """Proves the fixture itself works -- without this, a bug in
    block_non_local_network would make the two tests above pass for the
    wrong reason (nothing ever tried to leave the machine to begin with)."""
    with pytest.raises(Exception):
        httpx.get("https://api.groq.com/openai/v1/models", timeout=3)
