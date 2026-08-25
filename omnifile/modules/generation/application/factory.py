"""Composition root for the generation (answering) layer."""
from __future__ import annotations

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from omnifile.config.generation import GenerationConfig
    from omnifile.config.retrieval import RetrievalConfig
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.conversation.contracts.chat_store import ChatStore
    from omnifile.modules.generation.application.answer_service import AnswerService
    from omnifile.modules.generation.contracts.llm_client import LLMClient
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService


def build_answer_service(
    worker_config: "WorkerConfig",
    generation_config: "Optional[GenerationConfig]" = None,
    *,
    search_service: "Optional[ISearchService]" = None,
    llm_client: "Optional[LLMClient]" = None,
    metadata_db: "Optional[MetadataDB]" = None,
    hardened: bool = True,
    chat_store: "Optional[ChatStore]" = None,
    retrieval_config: "Optional[RetrievalConfig]" = None,
) -> "AnswerService":
    """Wire an AnswerService over the retrieval layer and an LLM adapter.

    Every collaborator is injectable so tests can supply a fake LLM (and fake
    stores) and never touch a network or an API key. ``chat_store`` is
    optional -- a caller that doesn't pass one gets today's stateless
    behaviour (no history, no persistence) unchanged.
    """
    from omnifile.config.generation import GenerationConfig
    from omnifile.modules.generation.application.answer_service import AnswerService

    generation_config = generation_config or GenerationConfig()

    if search_service is None:
        from omnifile.modules.retrieval.application.factory import build_search_service

        search_service = build_search_service(worker_config)
    if llm_client is None:
        from omnifile.modules.generation.infrastructure.openai_compatible import (
            OpenAICompatibleClient,
        )

        llm_client = OpenAICompatibleClient(generation_config)
    if metadata_db is None:
        from omnifile.modules.metadata_storage.infrastructure.postgres import (
            PostgresMetadataDB,
        )

        metadata_db = PostgresMetadataDB(worker_config.metadata_database_url)

    return AnswerService(
        search_service=search_service,
        llm_client=llm_client,
        metadata_db=metadata_db,
        hardened=hardened,
        chat_store=chat_store,
        history_window=generation_config.history_window,
        retrieval_config=retrieval_config,
        # Tied to the injection demo's switch, not because they defend the same
        # thing, but because that demo's claim is "this is the pre-hardening
        # system" -- leaving the grounding gate on would silently repair or
        # refuse the very answers it exists to display.
        enforce_grounding=hardened,
    )
