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
    from omnifile.modules.generation.application.answer_service import AnswerService
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService


def get_search_service(request: Request) -> "ISearchService":
    return request.app.state.search_service


def get_metadata_db(request: Request) -> "MetadataDB":
    return request.app.state.metadata_db


def get_answer_service(request: Request) -> "AnswerService":
    return request.app.state.answer_service
