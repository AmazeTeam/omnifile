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
    from omnifile.modules.agentic.contracts.operation_history import IOperationHistory
    from omnifile.modules.generation.contracts.llm_client import LLMClient
    from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore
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
    # Optional: when absent, moves still happen and are still undoable within
    # the process. Only cross-restart undo is lost. Recording history must
    # never be a precondition for the feature working.
    history: "Optional[IOperationHistory]" = None
    # Read-only. Used to widen each file's content excerpt beyond the stored
    # summary using chunks already produced by indexing. Absent means the
    # classifier falls back to the summary alone -- thinner input, never an
    # error.
    chunk_store: "Optional[ChunkStore]" = None
