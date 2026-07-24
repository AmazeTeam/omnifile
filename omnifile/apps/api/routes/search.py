"""GET /search -- the Search screen's only backend dependency.

Resolves ENGINEERING_TASKS.md #9 server-side: the frontend's ``SearchResult``
needs a ``path`` the retrieval layer's own dataclass doesn't carry (see
``modules/shared/schemas.py::SearchResult``). Rather than leave the frontend
doing a second per-result lookup, this endpoint joins against MetadataDB
itself -- the same pattern ``AnswerService._path_for`` already uses for
citations -- so one response has everything a result row needs.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Optional

from fastapi import APIRouter, Depends, Request, Query as QueryParam
from pydantic import BaseModel

from omnifile.apps.api.dependencies import get_metadata_db, get_search_service
from omnifile.modules.shared.schemas import Query, SearchStrategy

if TYPE_CHECKING:
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService
    from omnifile.modules.shared.schemas import SearchResult

logger = logging.getLogger(__name__)

router = APIRouter()


class SearchResultOut(BaseModel):
    """Explicit camelCase fields, not alias-generated -- keeps this first real
    endpoint's wire shape directly inspectable rather than routed through
    Pydantic's alias machinery. Mirrors lib/api/types.ts's SearchResult
    exactly; keep the two in sync by hand until an OpenAPI-generated client
    replaces this file's hand-written counterpart on the frontend.
    """

    vectorId: int
    jobId: str
    chunkIndex: int
    text: str
    score: float
    rank: int
    sources: list[str]
    pageNumber: Optional[int] = None
    sectionTitle: Optional[str] = None
    path: str
    modifiedAt: Optional[str] = None
    indexedAt: Optional[str] = None


@router.get("/search", response_model=list[SearchResultOut])
def search(
    request: Request,
    q: str = QueryParam(..., min_length=1),
    top_k: Optional[int] = QueryParam(None, ge=1, le=100),
    strategy: SearchStrategy = QueryParam(SearchStrategy.HYBRID),
    search_service: "ISearchService" = Depends(get_search_service),
    metadata_db: "MetadataDB" = Depends(get_metadata_db),
) -> list[SearchResultOut]:
    # No caller-supplied top_k falls back to the live, Settings-editable
    # default (RetrievalConfig.default_top_k on app.state) rather than a
    # value hardcoded here -- previously this endpoint's "10" was completely
    # disconnected from RetrievalConfig, so changing that setting would have
    # done nothing.
    effective_top_k = top_k if top_k is not None else request.app.state.retrieval_config.default_top_k
    results = search_service.search(Query(text=q, top_k=effective_top_k, strategy=strategy))
    resolved = (_to_out(r, metadata_db) for r in results)
    return [r for r in resolved if r is not None]


def _to_out(result: "SearchResult", metadata_db: "MetadataDB") -> Optional[SearchResultOut]:
    record = metadata_db.get_by_job_id(result.job_id)
    if record is None or record.basic is None:
        # Same call search_services.py already makes for an orphaned vector:
        # a result the UI can't name is worse than one fewer result.
        logger.warning("Job %s has no metadata record; dropping from results.", result.job_id)
        return None

    modified_at = (
        record.basic.last_modified.isoformat() if record.basic.last_modified else None
    )
    # No dedicated "indexed at" timestamp exists on MetadataRecord -- its own
    # created_at (when the metadata row was written during indexing) is the
    # closest real proxy, not a guess at a field that doesn't exist.
    indexed_at = record.created_at.isoformat()

    return SearchResultOut(
        vectorId=result.vector_id,
        jobId=result.job_id,
        chunkIndex=result.chunk_index,
        text=result.text,
        score=result.score,
        rank=result.rank,
        sources=result.sources,
        pageNumber=result.page_number,
        sectionTitle=result.section_title,
        path=str(record.basic.path),
        modifiedAt=modified_at,
        indexedAt=indexed_at,
    )
