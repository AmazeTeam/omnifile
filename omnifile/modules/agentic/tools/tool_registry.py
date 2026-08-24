"""ToolRegistry: name -> ITool lookup for the chat agent's tools node."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from omnifile.modules.agentic.contracts.tool import ITool
    from omnifile.modules.shared.schemas import ToolDefinition


class ToolRegistry:
    def __init__(self, tools: "list[ITool]") -> None:
        self._by_name = {tool.name: tool for tool in tools}

    def get(self, name: str) -> "ITool | None":
        return self._by_name.get(name)

    def definitions(self) -> "list[ToolDefinition]":
        return [tool.definition() for tool in self._by_name.values()]

    def __bool__(self) -> bool:
        return bool(self._by_name)
