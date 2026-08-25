"""Composition root for the organization agent.

Wires the REAL reused collaborators by default (LLMClient, MetadataDB,
ChunkStore, LocalFileOps, a MemorySaver checkpointer); every one is injectable
so tests supply fakes and a tmp-path filesystem.

Dependency semantics
--------------------
``None`` means "not supplied -- build the default". It does NOT mean "disable".
That distinction was previously impossible to express, which silently turned a
control condition into the treatment condition during evaluation (passing
``metadata_db=None`` to disable metadata built the real Postgres adapter
instead) and affects at least one existing test. Pass the ``DISABLED`` sentinel
to mean "explicitly off":

    build_organization_agent(cfg)                        # defaults
    build_organization_agent(cfg, metadata_db=fake)      # override
    build_organization_agent(cfg, metadata_db=DISABLED)  # genuinely no metadata

Existing callers are unaffected: ``None`` behaves exactly as it always did.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Optional

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from omnifile.config.agent import AgentConfig
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.agentic.contracts.file_ops import IFileOps
    from omnifile.modules.agentic.contracts.organization_agent import IOrganizationAgent
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService

    # The injectable dependencies below are annotated ``Any`` rather than their
    # port types, because each also accepts the DISABLED sentinel. Their port
    # types are therefore not referenced here -- they are documented in the
    # module docstring and enforced by AgentDeps, which is where they belong.


class _Disabled:
    """Sentinel: this dependency is explicitly switched off, not merely absent."""

    _instance: "Optional[_Disabled]" = None

    def __new__(cls) -> "_Disabled":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "DISABLED"

    def __bool__(self) -> bool:
        return False


DISABLED = _Disabled()


def _resolve(value: Any, build):
    """``None`` -> build the default; ``DISABLED`` -> None; anything else -> itself."""
    if value is DISABLED:
        return None
    if value is None:
        return build()
    return value


def build_organization_agent(
    worker_config: "WorkerConfig",
    agent_config: "Optional[AgentConfig]" = None,
    *,
    llm_client: "Any" = None,
    # The provider config the agent should classify with. Added upstream to
    # stop the factory constructing a fresh GenerationConfig() default, which
    # meant a user on local/Ollama still had filenames sent to Groq. Kept as a
    # parameter (rather than replaced by the route passing a built client)
    # because callers with no route context -- the worker CLI, tests -- need it
    # too.
    generation_config=None,
    metadata_db: "Any" = None,
    chunk_store: "Any" = None,
    file_ops: "Optional[IFileOps]" = None,
    search_service: "Optional[ISearchService]" = None,
    history: "Any" = None,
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

    def _metadata_db():
        from omnifile.modules.metadata_storage.infrastructure.postgres import (
            PostgresMetadataDB,
        )

        return PostgresMetadataDB(worker_config.metadata_database_url)

    def _chunk_store():
        if not worker_config.metadata_database_url:
            return None
        from omnifile.modules.metadata_storage.infrastructure.postgres_chunks import (
            PostgresChunkStore,
        )

        try:
            return PostgresChunkStore(worker_config.metadata_database_url)
        except Exception:  # noqa: BLE001 - richer input is an optimisation
            logger.warning(
                "Chunk store unavailable; classification will use stored summaries only.",
                exc_info=True,
            )
            return None

    def _llm_client():
        from omnifile.config.generation import GenerationConfig
        from omnifile.modules.generation.infrastructure.openai_compatible import (
            OpenAICompatibleClient,
        )

        # No key -> no client; propose_scheme then uses its deterministic
        # fallback and says so in a warning.
        gen = generation_config or GenerationConfig()
        return OpenAICompatibleClient(gen) if gen.api_keys else None

    def _history():
        if not worker_config.metadata_database_url:
            return None
        from omnifile.modules.agentic.infrastructure.postgres_history import (
            PostgresOperationHistory,
        )

        try:
            # Constructing this opens nothing -- the adapter connects on first
            # use (see its _ensure_schema). So a machine with no database
            # reachable pays nothing here, and only a run that actually moved
            # files discovers that history is unavailable, where it is caught
            # and logged without failing the moves that already succeeded.
            return PostgresOperationHistory(worker_config.metadata_database_url)
        except Exception:  # noqa: BLE001 - history is a nicety, moves are the feature
            logger.warning(
                "Organization history unavailable; undo will not survive a restart.",
                exc_info=True,
            )
            return None

    if checkpointer is None:
        from langgraph.checkpoint.memory import MemorySaver

        checkpointer = MemorySaver()

    deps = AgentDeps(
        config=agent_config,
        file_ops=file_ops,
        metadata_db=_resolve(metadata_db, _metadata_db),
        chunk_store=_resolve(chunk_store, _chunk_store),
        llm_client=_resolve(llm_client, _llm_client),
        search_service=search_service,
        history=_resolve(history, _history),
    )
    return OrganizationAgent(deps, checkpointer)


def build_chat_agent(
    worker_config: "WorkerConfig",
    generation_config=None,
    chat_agent_config: "Any" = None,
    *,
    llm_client: "Any" = None,
    rag_answerer: "Any" = None,
    search_service: "Any" = None,
    metadata_db: "Any" = None,
    organization_agent_factory: "Any" = None,
    plan_registry: "Any" = None,
    chat_store: "Any" = None,
    retrieval_config: "Any" = None,
):
    """Build a ready-to-run ChatAgent.

    ``organization_agent_factory`` (a zero-arg callable building a fresh
    IOrganizationAgent, mirroring how apps/api/routes/organize.py builds one
    per analysis) defaults to a real one wired from ``worker_config`` --
    pass ``DISABLED`` to omit the propose_organization tool entirely (cloud's
    build: no local filesystem, see docs/agentic/chat_agent_plan.md §8).
    """
    from omnifile.config.chat_agent import CHAT_SYSTEM_PROMPT, ChatAgentConfig
    from omnifile.config.generation import GenerationConfig
    from omnifile.modules.agentic.application.chat_agent import ChatAgent
    from omnifile.modules.agentic.application.plan_registry import default_registry
    from omnifile.modules.generation.application.rag_answerer import RagAnswerer
    from omnifile.modules.generation.infrastructure.openai_compatible import (
        OpenAICompatibleClient,
    )

    generation_config = generation_config or GenerationConfig()
    chat_agent_config = chat_agent_config or ChatAgentConfig()

    def _llm_client():
        return OpenAICompatibleClient(generation_config)

    def _search_service():
        from omnifile.modules.retrieval.application.factory import build_search_service

        return build_search_service(worker_config)

    def _metadata_db():
        from omnifile.modules.metadata_storage.infrastructure.postgres import (
            PostgresMetadataDB,
        )

        return PostgresMetadataDB(worker_config.metadata_database_url)

    resolved_llm = _resolve(llm_client, _llm_client)

    def _rag_answerer():
        return RagAnswerer(
            _resolve(search_service, _search_service),
            resolved_llm,
            _resolve(metadata_db, _metadata_db),
            retrieval_config=retrieval_config,
        )

    def _organization_agent_factory():
        return lambda: build_organization_agent(worker_config, generation_config=generation_config)

    return ChatAgent(
        config=chat_agent_config,
        llm_client=resolved_llm,
        system_prompt=CHAT_SYSTEM_PROMPT,
        rag_answerer=_resolve(rag_answerer, _rag_answerer),
        organization_agent_factory=_resolve(
            organization_agent_factory, _organization_agent_factory
        ),
        plan_registry=_resolve(plan_registry, lambda: default_registry),
        # No "build a default" here, unlike the other collaborators: a
        # ChatStore needs a caller-chosen backend (desktop vs. cloud), and
        # None legitimately means "no persistence" -- same convention
        # build_answer_service already established for this exact parameter.
        chat_store=chat_store,
        history_window=generation_config.history_window,
    )
