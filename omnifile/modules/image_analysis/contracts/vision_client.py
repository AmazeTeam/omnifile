"""Provider-agnostic vision-language model port.

The image-analysis stage depends on this interface, never on a concrete SDK, so
the VLM provider (Groq for the POC, a locally-served open model in production)
is swappable behind it -- the same "AI provider agnostic" constraint the text
generation layer follows (docs/components/agentic.md).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from omnifile.modules.shared.schemas import ImageAnalysis


class IVisionClient(ABC):
    """A VLM that describes and transcribes one image."""

    @abstractmethod
    def analyze(self, image_path: Path) -> ImageAnalysis:
        """Analyse the image at ``image_path`` and return its structured result.

        Implementations own their own transient-failure retry policy; a raised
        exception means the image could not be analysed after retries and the
        caller should record the failure.
        """
