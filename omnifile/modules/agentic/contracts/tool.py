"""ITool: the extensibility seam for agent capabilities."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from omnifile.modules.shared.schemas import ToolDefinition, ToolResult


class ITool(ABC):
    """A named agent capability. Tools are how the agent reaches OmniFile/the OS."""

    name: str
    description: str

    @abstractmethod
    def definition(self) -> "ToolDefinition":
        """The JSON-schema shape sent to the LLM so it can decide to call this."""

    @abstractmethod
    def run(self, **kwargs: Any) -> "ToolResult":
        """Execute the tool with the LLM-supplied keyword arguments."""
