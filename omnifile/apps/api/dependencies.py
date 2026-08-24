"""Composition root for apps/api -- builds the heavy singletons once at
startup and hands them out via FastAPI's dependency system.

``build_search_service`` loads an embedding model and opens store
connections; it must not be rebuilt per-request. ``main.py``'s lifespan
builds it once into ``app.state``; the functions below just read it back out.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import Request

if TYPE_CHECKING:
    from omnifile.config.generation import GenerationConfig
    from omnifile.config.omni import OmniPricingConfig
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.agentic.contracts.chat_agent import IChatAgent
    from omnifile.modules.buffer.contracts.buffer import IImageJobQueue, IJobQueue
    from omnifile.modules.conversation.contracts.chat_store import ChatStore
    from omnifile.modules.generation.application.answer_service import AnswerService
    from omnifile.modules.licensing.contracts.license_store import LicenseStore
    from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService
    from omnifile.modules.storage.contracts.vector_store import IVectorStore
    from omnifile.modules.text_indexing.contracts.engine import ITextIndexingEngine


def get_search_service(request: Request) -> "ISearchService":
    return request.app.state.search_service


def get_metadata_db(request: Request) -> "MetadataDB":
    return request.app.state.metadata_db


def get_answer_service(request: Request) -> "AnswerService":
    return request.app.state.answer_service


def get_chat_agent(request: Request) -> "IChatAgent":
    return request.app.state.chat_agent


def get_indexing_engine(request: Request) -> "ITextIndexingEngine":
    return request.app.state.indexing_engine


def get_chunk_store(request: Request) -> "ChunkStore":
    return request.app.state.chunk_store


def get_jobs_queue(request: Request) -> "IJobQueue":
    return request.app.state.jobs_queue


def get_image_queue(request: Request) -> "IImageJobQueue":
    return request.app.state.image_queue


def get_vector_store(request: Request) -> "IVectorStore":
    return request.app.state.vector_store


def get_worker_config(request: Request) -> "WorkerConfig":
    return request.app.state.worker_config


def get_chat_store(request: Request) -> "ChatStore":
    return request.app.state.chat_store


def get_generation_config(request: Request) -> "GenerationConfig":
    """The LLM config actually in force, including anything persisted or changed
    at runtime via POST /settings.

    Needed because a route that builds its own ``GenerationConfig()`` gets the
    dataclass *defaults*, not the user's settings -- which is what the
    organization route was doing, so changing the model in Settings had no
    effect on Organization and no way to find out.
    """
    return request.app.state.generation_config


def get_license_store(request: Request) -> "LicenseStore":
    return request.app.state.license_store


def get_omni_pricing(request: Request) -> "OmniPricingConfig":
    return request.app.state.omni_pricing
