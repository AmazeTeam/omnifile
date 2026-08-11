"""Composition root for the organization agent.

Wires the REAL reused collaborators by default (LLMClient, MetadataDB,
LocalFileOps, a MemorySaver checkpointer); every one is injectable so tests
supply fakes and a tmp-path filesystem.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from omnifile.config.agent import AgentConfig
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.agentic.contracts.file_ops import IFileOps
    from omnifile.modules.agentic.contracts.organization_agent import IOrganizationAgent
    from omnifile.modules.generation.contracts.llm_client import LLMClient
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService


def build_organization_agent(
    worker_config: "WorkerConfig",
    agent_config: "Optional[AgentConfig]" = None,
    *,
    llm_client: "Optional[LLMClient]" = None,
    generation_config=None,
    metadata_db: "Optional[MetadataDB]" = None,
    file_ops: "Optional[IFileOps]" = None,
    search_service: "Optional[ISearchService]" = None,
    checkpointer=None,
) -> "IOrganizationAgent":
    """Build a ready-to-run OrganizationAgent from ``worker_config``."""
    from omnifile.config.agent import AgentConfig
    from omnifile.modules.agentic.application.agent import OrganizationAgent
    from omnifile.modules.agentic.application.deps import AgentDeps

    agent_config = agent_config or AgentConfig()

    if file_ops is None:
        from omnifile.modules.agentic.infrastructure.local_file_ops import LocalFileOps

        file_ops = LocalFileOps()
    if metadata_db is None:
        from omnifile.modules.metadata_storage.infrastructure.postgres import (
            PostgresMetadataDB,
        )

        metadata_db = PostgresMetadataDB(worker_config.metadata_database_url)
    if llm_client is None:
        from omnifile.config.generation import GenerationConfig
        from omnifile.modules.generation.infrastructure.openai_compatible import (
            OpenAICompatibleClient,
        )

        # generation_config is what routes the organization agent to the
        # user's selected provider. Falling back to GenerationConfig() here is
        # only for callers with no provider context (tests, the worker CLI);
        # apps/api passes app.state's config, because constructing a fresh
        # default meant local mode still sent filenames to Groq.
        gen = generation_config or GenerationConfig()
        llm_client = OpenAICompatibleClient(gen) if gen.api_keys else None
    if checkpointer is None:
        from langgraph.checkpoint.memory import MemorySaver

        checkpointer = MemorySaver()

    deps = AgentDeps(
        config=agent_config,
        file_ops=file_ops,
        metadata_db=metadata_db,
        llm_client=llm_client,
        search_service=search_service,
    )
    return OrganizationAgent(deps, checkpointer)
