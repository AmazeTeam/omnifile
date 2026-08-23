"""GET /search -- tenant-scoped, structurally identical to
apps/api/routes/search.py's desktop endpoint. Only the dependency differs:
TenantServices (resolved from the authenticated session) instead of one
global app.state singleton. The wire shape (SearchResultOut) is shared from
apps/api_shared/wire.py, not duplicated -- apps/api_cloud still never
imports from apps/api (desktop) directly; both import this third, neutral
module instead.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Optional

from fastapi import APIRouter, Depends, HTTPException, Query as QueryParam

from omnifile.apps.api_cloud.dependencies import get_tenant_services
from omnifile.apps.api_shared.wire import (
    FilterFieldOut,
    FilterOptionOut,
    FiltersOut,
    SearchResultOut,
    parse_filter_clauses,
)
from omnifile.modules.retrieval.domain.filter_registry import FILTER_REGISTRY
from omnifile.modules.shared.schemas import Query, SearchStrategy

if TYPE_CHECKING:
    from omnifile.apps.api_cloud.tenant_services import TenantServices
    from omnifile.modules.shared.schemas import SearchResult

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/search/filters", response_model=FiltersOut)
def search_filters(services: "TenantServices" = Depends(get_tenant_services)) -> FiltersOut:
    """Structurally identical to the desktop endpoint of the same name --
    see apps/api/routes/search.py's docstring."""
    return FiltersOut(
        filters=[
            FilterFieldOut(
                field=spec.name,
                label=spec.label,
                description=spec.description,
                valueType=spec.value_type.value,
                operators=[op.value for op in spec.operators],
                options=(
                    [FilterOptionOut(value=o.value, label=o.label) for o in spec.options_resolver(services.metadata_db)]
                    if spec.options_resolver is not None
                    else None
                ),
            )
            for spec in FILTER_REGISTRY.values()
        ]
    )


@router.get("/search", response_model=list[SearchResultOut])
def search(
    q: str = QueryParam(..., min_length=1),
    top_k: int = QueryParam(10, ge=1, le=100),
    strategy: SearchStrategy = QueryParam(SearchStrategy.HYBRID),
    source_type: Optional[str] = QueryParam(
        None, pattern="^(document|image)$", alias="sourceType"
    ),
    filters: Optional[str] = QueryParam(None, alias="filters"),
    services: "TenantServices" = Depends(get_tenant_services),
) -> list[SearchResultOut]:
    try:
        parsed_filters = parse_filter_clauses(filters) if filters is not None else None
        query = Query(
            text=q, top_k=top_k, strategy=strategy,
            source_type=source_type, filters=parsed_filters,
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc
    results = services.search_service.search(query)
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
        sourceKind=result.source_kind,
        imageIndex=result.image_index,
    )
