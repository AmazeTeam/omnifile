"""AgentDeps: the collaborators the graph nodes are closed over.

Assembled by the factory. Nodes are higher-order functions closed over this,
so they stay testable (inject fakes) and never reach for globals.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from omnifile.config.agent import AgentConfig
    from omnifile.modules.agentic.contracts.file_ops import IFileOps
    from omnifile.modules.generation.contracts.llm_client import LLMClient
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService


@dataclass
class AgentDeps:
    """Everything the nodes need. Only ``file_ops`` mutates anything."""

    config: "AgentConfig"
    file_ops: "IFileOps"
    metadata_db: "Optional[MetadataDB]" = None
    llm_client: "Optional[LLMClient]" = None
    search_service: "Optional[ISearchService]" = None
