"""Ollama adapter for IModelRegistry -- talks to Ollama's own management API
(/api/tags, /api/pull), not its OpenAI-compatible /v1 surface (that layer has
no concept of "list installed models" or "pull one").
"""
from __future__ import annotations

import json
from typing import Callable

import httpx

from omnifile.modules.model_management.contracts.model_registry import (
    IModelRegistry,
    InstalledModel,
    ModelRegistryError,
    PullProgress,
)

DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"


class OllamaModelClient(IModelRegistry):
    def __init__(self, base_url: str = DEFAULT_OLLAMA_BASE_URL, timeout_s: float = 30.0):
        self.base_url = base_url
        self._client = httpx.Client(base_url=base_url, timeout=timeout_s)

    def list_installed(self) -> list[InstalledModel]:
        try:
            response = self._client.get("/api/tags")
            response.raise_for_status()
        except httpx.ConnectError as exc:
            raise ModelRegistryError(
                f"Ollama isn't reachable at {self.base_url}. Is it running?"
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise ModelRegistryError(
                f"Ollama returned {exc.response.status_code} listing models."
            ) from exc

        return [
            InstalledModel(
                name=m["name"],
                size_bytes=m.get("size", 0),
                digest=m.get("digest", ""),
                modified_at=m.get("modified_at"),
            )
            for m in response.json().get("models", [])
        ]

    def model_exists(self, name: str) -> bool:
        return any(names_match(m.name, name) for m in self.list_installed())

    def pull(self, name: str, on_progress: Callable[[PullProgress], None]) -> None:
        """Streams Ollama's NDJSON pull response, calling ``on_progress`` once
        per line. A pull with no timeout set here: a multi-GB model download
        can legitimately take many minutes, and the streaming connection
        itself is what proves it's still alive -- a fixed wall-clock timeout
        on this call would abort a real, in-progress download."""
        try:
            with self._client.stream(
                "POST",
                "/api/pull",
                json={"model": name, "stream": True},
                timeout=None,
            ) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line:
                        continue
                    payload = json.loads(line)
                    if "error" in payload:
                        progress = PullProgress(
                            status=payload.get("status", "error"),
                            done=True,
                            error=payload["error"],
                        )
                        on_progress(progress)
                        raise ModelRegistryError(payload["error"])
                    status = payload.get("status", "")
                    progress = PullProgress(
                        status=status,
                        completed_bytes=payload.get("completed", 0),
                        total_bytes=payload.get("total", 0),
                        done=status == "success",
                    )
                    on_progress(progress)
        except httpx.ConnectError as exc:
            raise ModelRegistryError(
                f"Ollama isn't reachable at {self.base_url}. Is it running?"
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise ModelRegistryError(
                f"Ollama returned {exc.response.status_code} pulling '{name}'."
            ) from exc


def names_match(installed: str, wanted: str) -> bool:
    """Ollama model names carry an implicit ':latest' tag; a user (or our own
    recommendation table) typing the untagged form should still match."""
    if installed == wanted:
        return True
    return installed == f"{wanted}:latest" or f"{installed}:latest" == wanted
