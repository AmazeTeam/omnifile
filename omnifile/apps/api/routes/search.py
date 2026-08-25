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

from fastapi import APIRouter, Depends, HTTPException, Request, Query as QueryParam

from omnifile.modules.retrieval.domain.relevance import relevance_of
from omnifile.apps.api.dependencies import get_metadata_db, get_search_service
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
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService
    from omnifile.modules.shared.schemas import SearchResult

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/search/filters", response_model=FiltersOut)
def search_filters(metadata_db: "MetadataDB" = Depends(get_metadata_db)) -> FiltersOut:
    """Discovery endpoint: describes every field Search can filter on --
    name, value type, allowed operators, and (for enumerable fields) legal
    values -- self-describing enough for the frontend's filter panel (or,
    eventually, an LLM tool) to build from this response alone, without
    hardcoded knowledge of what's filterable. See
    modules/retrieval/domain/filter_registry.py for the registry this
    mirrors."""
    return FiltersOut(
        filters=[
            FilterFieldOut(
                field=spec.name,
                label=spec.label,
                description=spec.description,
                valueType=spec.value_type.value,
                operators=[op.value for op in spec.operators],
                options=(
                    [FilterOptionOut(value=o.value, label=o.label) for o in spec.options_resolver(metadata_db)]
                    if spec.options_resolver is not None
                    else None
                ),
            )
            for spec in FILTER_REGISTRY.values()
        ]
    )


@router.get("/search", response_model=list[SearchResultOut])
def search(
    request: Request,
    q: str = QueryParam(..., min_length=1),
    top_k: Optional[int] = QueryParam(None, ge=1, le=100),
    # No caller-supplied strategy falls back to the Settings-editable default
    # (RetrievalConfig.search_mode) below, mirroring top_k's own fallback --
    # the frontend never sends this param today, so this is what actually
    # decides Search's dense/sparse/hybrid behavior in practice.
    strategy: Optional[SearchStrategy] = QueryParam(None),
    source_type: Optional[str] = QueryParam(
        None, pattern="^(document|image)$", alias="sourceType"
    ),
    # Search's extensible filter system: a single JSON-encoded array of
    # {"field", "operator", "value"} clauses, e.g.
    # ?filters=[{"field":"extension","operator":"in","value":["pdf"]}].
    # Validated against FILTER_REGISTRY -- see parse_filter_clauses.
    filters: Optional[str] = QueryParam(None, alias="filters"),
    search_service: "ISearchService" = Depends(get_search_service),
    metadata_db: "MetadataDB" = Depends(get_metadata_db),
) -> list[SearchResultOut]:
    # No caller-supplied top_k falls back to the live, Settings-editable
    # default (RetrievalConfig.default_top_k on app.state) rather than a
    # value hardcoded here -- previously this endpoint's "10" was completely
    # disconnected from RetrievalConfig, so changing that setting would have
    # done nothing.
    effective_top_k = top_k if top_k is not None else request.app.state.retrieval_config.default_top_k
    effective_strategy = (
        strategy if strategy is not None else request.app.state.retrieval_config.search_mode
    )
    try:
        # json.JSONDecodeError subclasses ValueError, so malformed JSON,
        # an unknown field/operator (FilterClause.__post_init__), and a
        # missing "field"/"operator"/"value" key (KeyError) all land here.
        parsed_filters = parse_filter_clauses(filters) if filters is not None else None
        query = Query(
            text=q, top_k=effective_top_k, strategy=effective_strategy,
            source_type=source_type, filters=parsed_filters,
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc
    results = search_service.search(query)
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
        relevance=relevance_of(result),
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
