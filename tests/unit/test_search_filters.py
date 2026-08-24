"""The generic filter mechanism itself: the registry, FilterClause value-shape
validation, and how HybridSearchService._resolve_filters splits pre-fusion
clauses from source_type (which must never travel through Query.filters).
See tests/unit/test_file_type_filter.py for extension-specific coverage
through a real HybridSearchService.search() call.
"""
from __future__ import annotations

import pytest

from omnifile.modules.retrieval.domain.filter_registry import FILTER_REGISTRY
from omnifile.modules.shared.schemas import FilterClause


def test_every_registry_entry_has_at_least_one_operator():
    for spec in FILTER_REGISTRY.values():
        assert spec.operators, f"{spec.name} has no operators"


def test_only_source_type_is_not_pre_fusion():
    non_pre_fusion = [name for name, spec in FILTER_REGISTRY.items() if not spec.resolves_pre_fusion]
    assert non_pre_fusion == ["source_type"], (
        "source_type is the one field that lives on the chunk, not the file, "
        "and must stay outside the pre-fusion job_id/vector_id resolution "
        "path -- see filter_registry.py's module docstring"
    )


def test_unknown_field_raises():
    with pytest.raises(ValueError, match="Unknown filter field"):
        FilterClause(field="not_a_real_field", operator="eq", value="x")


def test_disallowed_operator_for_field_raises():
    with pytest.raises(ValueError, match="not allowed"):
        FilterClause(field="extension", operator="gte", value="pdf")


def test_in_operator_requires_a_non_empty_list():
    with pytest.raises(ValueError):
        FilterClause(field="extension", operator="in", value="pdf")  # scalar, not a list
    with pytest.raises(ValueError):
        FilterClause(field="extension", operator="in", value=[])


def test_between_requires_a_two_item_value_in_order():
    FilterClause(field="size_bytes", operator="between", value=[0, 1000])  # must not raise
    with pytest.raises(ValueError):
        FilterClause(field="size_bytes", operator="between", value=[1000])
    with pytest.raises(ValueError):
        FilterClause(field="size_bytes", operator="between", value=[1000, 0])  # low > high


def test_scalar_operator_rejects_a_list_value():
    with pytest.raises(ValueError):
        FilterClause(field="size_bytes", operator="gte", value=[1000])


def test_source_type_options_use_the_document_image_vocabulary():
    """Not the chunk's internal source_kind ("text"/"image") -- the same
    UI-facing vocabulary Query.source_type already uses."""
    spec = FILTER_REGISTRY["source_type"]
    values = {o.value for o in spec.options_resolver(None)}
    assert values == {"document", "image"}


def test_folder_field_has_no_static_options():
    """No first-class folder/source entity exists server-side -- the
    frontend sources folder choices from Library's own store instead."""
    assert FILTER_REGISTRY["folder"].options_resolver is None


def test_a_source_type_clause_in_query_filters_raises_at_construction():
    """source_type has its own dedicated Query.source_type field and its own
    post-fusion mechanism (HybridSearchService._filter_by_source_type). A
    clause for it reaching Query.filters means a caller built the query
    incorrectly -- caught here, at Query construction, not deep inside
    HybridSearchService.search(): every route's Query(...) call already
    runs inside a try/except, so this surfaces as a clean 400, not a raw
    500 partway through search() (found live)."""
    with pytest.raises(ValueError, match="source_type"):
        from omnifile.modules.shared.schemas import Query

        Query(
            text="anything",
            filters=[FilterClause(field="source_type", operator="in", value=["document"])],
        )


def test_resolve_filters_also_guards_against_a_source_type_clause():
    """Defense in depth, in case a Query is ever constructed in a way that
    bypasses __post_init__ (e.g. object.__setattr__ on a frozen dataclass):
    HybridSearchService._resolve_filters must independently reject a
    non-pre-fusion clause rather than mis-routing it into MetadataDB."""
    from omnifile.config.retrieval import RetrievalConfig
    from omnifile.modules.retrieval.application.search_services import HybridSearchService

    class _UnusedChunkStore:
        def get_vector_ids_by_jobs(self, job_ids):
            return []

    class _UnusedMetadataDB:
        def list_job_ids_matching(self, filters):
            return []

    class _UnusedRetriever:
        def retrieve(self, text, top_k, allowed_vector_ids=None):
            return []

        def refresh(self):
            pass

    service = HybridSearchService(
        dense=_UnusedRetriever(),
        sparse=_UnusedRetriever(),
        chunk_store=_UnusedChunkStore(),
        config=RetrievalConfig(use_reranker=False),
        metadata_db=_UnusedMetadataDB(),
        reranker=None,
    )
    with pytest.raises(ValueError, match="source_type"):
        service._resolve_filters([FilterClause(field="source_type", operator="in", value=["document"])])
