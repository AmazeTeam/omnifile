"""GET /search -- tenant-scoped, structurally identical to
apps/api/routes/search.py's desktop endpoint. Only the dependency differs:
TenantServices (resolved from the authenticated session) instead of one
global app.state singleton.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Optional

from fastapi import APIRouter, Depends, Query as QueryParam
from pydantic import BaseModel

from omnifile.apps.api_cloud.dependencies import get_tenant_services
from omnifile.modules.shared.schemas import Query, SearchStrategy

if TYPE_CHECKING:
    from omnifile.apps.api_cloud.tenant_services import TenantServices
    from omnifile.modules.shared.schemas import SearchResult

logger = logging.getLogger(__name__)

router = APIRouter()


class SearchResultOut(BaseModel):
    """Deliberately duplicated from apps/api/routes/search.py's identically-
    named class rather than imported -- apps/api_cloud never imports from
    apps/api (desktop), by design (see HANDOFF.md's isolation rule). Keep
    the two in sync by hand if the wire shape ever changes."""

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
    q: str = QueryParam(..., min_length=1),
    top_k: int = QueryParam(10, ge=1, le=100),
    strategy: SearchStrategy = QueryParam(SearchStrategy.HYBRID),
    services: "TenantServices" = Depends(get_tenant_services),
) -> list[SearchResultOut]:
    results = services.search_service.search(Query(text=q, top_k=top_k, strategy=strategy))
    resolved = (_to_out(r, services) for r in results)
    return [r for r in resolved if r is not None]


def _to_out(result: "SearchResult", services: "TenantServices") -> Optional[SearchResultOut]:
    record = services.metadata_db.get_by_job_id(result.job_id)
    if record is None or record.basic is None:
        logger.warning("Job %s has no metadata record; dropping from results.", result.job_id)
        return None

    modified_at = (
        record.basic.last_modified.isoformat() if record.basic.last_modified else None
    )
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
