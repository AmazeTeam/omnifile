"""Ollama-backed EmbeddingService adapter.

Uses Ollama's own native /api/embed endpoint, NOT its OpenAI-compatible /v1
surface -- embeddings predate that compatibility layer and are still only
exposed natively. Implements the same port LocalEmbeddingService does, so
nothing above the port (chunking, storage, retrieval) needs to know which
adapter is behind it.
"""
from __future__ import annotations

import httpx

from omnifile.config.embedding import EmbeddingConfig
from omnifile.modules.embedding.contracts.embedding_service import (
    EmbeddingService,
    EmbeddingServiceError,
)
from omnifile.modules.shared.schemas import EmbeddingResult


class OllamaEmbeddingService(EmbeddingService):
    def __init__(self, config: EmbeddingConfig):
        self.config = config
        self._client = httpx.Client(
            base_url=config.ollama_base_url, timeout=config.request_timeout_s
        )

    def embed(self, chunks: list[dict], job_id: str) -> list[EmbeddingResult]:
        if not chunks:
            return []
        texts = [chunk["text"] for chunk in chunks]

        try:
            response = self._client.post(
                "/api/embed", json={"model": self.config.model, "input": texts}
            )
            response.raise_for_status()
        except httpx.ConnectError as exc:
            raise EmbeddingServiceError(
                f"Ollama isn't reachable at {self.config.ollama_base_url}. "
                "Is Ollama running?"
            ) from exc
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise EmbeddingServiceError(
                    f"Model '{self.config.model}' isn't installed. "
                    "Download it in Settings first."
                ) from exc
            raise EmbeddingServiceError(
                f"Ollama embedding request failed: {exc.response.status_code} "
                f"{exc.response.text[:200]}"
            ) from exc

        vectors = response.json()["embeddings"]
        return [
            EmbeddingResult(vector=vector, job_id=job_id, chunk_id=chunk["chunk_id"])
            for chunk, vector in zip(chunks, vectors)
        ]

    def start(self) -> None:
        """No-op: unlike LocalEmbeddingService, there's no background model
        weight load to kick off here (the constructor just opens an httpx
        client against an already-running Ollama server). Exists only so
        callers that unconditionally call ``.start()`` on whichever embedder
        they were given (see apps/api/main.py) work regardless of provider."""

    def probe_dimension(self) -> int:
        """One embedding call's vector length, for sizing the pgvector column
        when nothing is indexed yet -- mirrors LocalEmbeddingService's probe
        path in apps/api/main.py's _resolve_vector_dimension."""
        return len(self.embed([{"chunk_id": "probe", "text": "probe"}], "probe")[0].vector)
