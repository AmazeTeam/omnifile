"""ITool: the extensibility seam for agent capabilities."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class ITool(ABC):
    """A named agent capability. Tools are how the agent reaches OmniFile/the OS."""

    name: str
    description: str

    @abstractmethod
    def run(self, **kwargs: Any) -> Any:
        """Execute the tool with keyword arguments; return its result."""
