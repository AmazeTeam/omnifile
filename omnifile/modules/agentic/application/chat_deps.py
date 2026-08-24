"""ChatAgentDeps: the collaborators the chat graph's nodes are closed over.

Mirrors AgentDeps' shape for the organization graph -- nodes are higher-order
functions closed over this, so they stay testable and never reach globals.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from omnifile.config.chat_agent import ChatAgentConfig
    from omnifile.modules.agentic.tools.tool_registry import ToolRegistry
    from omnifile.modules.generation.contracts.llm_client import LLMClient


@dataclass
class ChatAgentDeps:
    config: "ChatAgentConfig"
    llm_client: "LLMClient"
    tool_registry: "ToolRegistry"
