"""Port for a local model runtime's own management surface (list/pull
installed models) -- separate from EmbeddingService/LLMClient/IVisionClient,
which only ever *use* a model that's assumed already there. This port answers
"is it there" and "get it there", which none of those need and none of them
should be widened to cover.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, Optional


@dataclass(frozen=True)
class InstalledModel:
    name: str
    size_bytes: int
    digest: str
    modified_at: Optional[str] = None


@dataclass(frozen=True)
class PullProgress:
    """One update in a model download. ``status`` is Ollama's own free-text
    stage name (e.g. "pulling manifest", "downloading", "verifying sha256
    digest", "success") -- passed through rather than mapped onto an enum,
    since the UI only ever needs completed/total for a progress bar plus the
    raw status line as a label."""

    status: str
    completed_bytes: int = 0
    total_bytes: int = 0
    done: bool = False
    error: Optional[str] = None

    @property
    def fraction(self) -> float:
        if self.total_bytes <= 0:
            return 0.0
        return min(1.0, self.completed_bytes / self.total_bytes)


class IModelRegistry(ABC):
    """Responsibility: know what's installed on the local model runtime, and
    be able to fetch what isn't -- yet. One adapter per local runtime
    (currently only Ollama; the port exists so a second one wouldn't need
    route/UI changes, mirroring every other port in this codebase)."""

    @abstractmethod
    def list_installed(self) -> list[InstalledModel]:
        """Every model currently pulled. Raises ModelRegistryError if the
        runtime isn't reachable."""

    @abstractmethod
    def model_exists(self, name: str) -> bool:
        """Whether ``name`` is already installed -- cheap, no download."""

    @abstractmethod
    def pull(self, name: str, on_progress: Callable[[PullProgress], None]) -> None:
        """Download ``name``, calling ``on_progress`` for each update the
        runtime reports (typically many times over a real download). Raises
        ModelRegistryError on failure; the final callback before that has
        ``error`` set."""


class ModelRegistryError(Exception):
    """Runtime unreachable, or a pull failed outright (not just progress
    reporting an error mid-stream, which goes through PullProgress.error
    instead so a caller mid-poll doesn't need to catch an exception from a
    background thread)."""
