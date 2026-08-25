"""Route-level tests for GET /search's `filters` query param and the new
GET /search/filters discovery endpoint -- no real backend, search_service/
metadata_db are fakes wired in via dependency_overrides so this runs
without PostgreSQL."""
from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from omnifile.apps.api.dependencies import get_metadata_db, get_search_service
from omnifile.apps.api.routes.search import router
from omnifile.modules.shared.schemas import Query, SearchStrategy


class FakeSearchService:
    def __init__(self) -> None:
        self.last_query: Query | None = None

    def search(self, query: Query):
        self.last_query = query
        return []


class FakeMetadataDB:
    def get_by_job_id(self, job_id: str):
        return None


class FakeRetrievalConfig:
    default_top_k = 10
    search_mode = SearchStrategy.HYBRID


def _client(search_service: FakeSearchService) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.state.retrieval_config = FakeRetrievalConfig()
    app.dependency_overrides[get_search_service] = lambda: search_service
    app.dependency_overrides[get_metadata_db] = lambda: FakeMetadataDB()
    return TestClient(app)


def test_no_filters_param_means_unfiltered():
    service = FakeSearchService()
    resp = _client(service).get("/search", params={"q": "hello"})
    assert resp.status_code == 200
    assert service.last_query.filters is None


def test_filters_param_becomes_a_clause_list():
    service = FakeSearchService()
    filters = json.dumps([{"field": "extension", "operator": "in", "value": ["pdf", "docx"]}])
    resp = _client(service).get("/search", params={"q": "hello", "filters": filters})
    assert resp.status_code == 200
    assert len(service.last_query.filters) == 1
    clause = service.last_query.filters[0]
    assert (clause.field, clause.operator, clause.value) == ("extension", "in", ["pdf", "docx"])


def test_unknown_extension_returns_400_not_500():
    service = FakeSearchService()
    filters = json.dumps([{"field": "extension", "operator": "in", "value": ["exe"]}])
    resp = _client(service).get("/search", params={"q": "hello", "filters": filters})
    assert resp.status_code == 400


def test_a_source_type_clause_in_filters_returns_400_not_500():
    """Regression guard, found live: source_type has its own dedicated
    sourceType query param and must never travel through `filters` --
    sending it there used to raise deep inside HybridSearchService.search(),
    outside the route's try/except, surfacing as a raw 500. Now caught at
    Query construction, inside the same try/except every other bad filter
    already goes through."""
    service = FakeSearchService()
    filters = json.dumps([{"field": "source_type", "operator": "in", "value": ["document"]}])
    resp = _client(service).get("/search", params={"q": "hello", "filters": filters})
    assert resp.status_code == 400


def test_unknown_field_returns_400():
    service = FakeSearchService()
    filters = json.dumps([{"field": "not_a_real_field", "operator": "eq", "value": "x"}])
    resp = _client(service).get("/search", params={"q": "hello", "filters": filters})
    assert resp.status_code == 400


def test_malformed_json_returns_400_not_500():
    service = FakeSearchService()
    resp = _client(service).get("/search", params={"q": "hello", "filters": "not json"})
    assert resp.status_code == 400


def test_empty_filters_array_returns_400():
    service = FakeSearchService()
    resp = _client(service).get("/search", params={"q": "hello", "filters": "[]"})
    assert resp.status_code == 400


def test_size_bytes_between_filter_round_trips():
    service = FakeSearchService()
    filters = json.dumps([{"field": "size_bytes", "operator": "between", "value": [0, 1000]}])
    resp = _client(service).get("/search", params={"q": "hello", "filters": filters})
    assert resp.status_code == 200
    clause = service.last_query.filters[0]
    assert (clause.field, clause.operator, clause.value) == ("size_bytes", "between", [0, 1000])


def test_last_modified_date_filter_is_parsed_to_a_real_datetime():
    """JSON has no date type -- ISO-8601 strings on the wire must become real
    datetime objects before reaching SQL, or a timestamptz column comparison
    against untyped text would fail (see wire.py's parse_filter_clauses)."""
    service = FakeSearchService()
    filters = json.dumps([{"field": "last_modified", "operator": "gte", "value": "2026-01-01T00:00:00"}])
    resp = _client(service).get("/search", params={"q": "hello", "filters": filters})
    assert resp.status_code == 200
    from datetime import datetime

    clause = service.last_query.filters[0]
    assert clause.value == datetime.fromisoformat("2026-01-01T00:00:00")


def test_folder_filter_value_is_normalized():
    service = FakeSearchService()
    filters = json.dumps([{"field": "folder", "operator": "prefix", "value": "C:/Docs"}])
    resp = _client(service).get("/search", params={"q": "hello", "filters": filters})
    assert resp.status_code == 200
    clause = service.last_query.filters[0]
    # normalize_folder_prefix lowercases and adds a trailing separator.
    assert clause.value.endswith("\\") or clause.value.endswith("/")
    assert clause.value == clause.value.lower()


def test_search_filters_discovery_endpoint_lists_every_registry_field():
    service = FakeSearchService()
    resp = _client(service).get("/search/filters")
    assert resp.status_code == 200
    body = resp.json()
    fields = {f["field"] for f in body["filters"]}
    assert fields == {"extension", "size_bytes", "last_modified", "indexed_at", "folder", "source_type"}
    extension_entry = next(f for f in body["filters"] if f["field"] == "extension")
    assert extension_entry["valueType"] == "string_enum"
    assert "in" in extension_entry["operators"]
    assert extension_entry["options"] is not None and len(extension_entry["options"]) > 0
    folder_entry = next(f for f in body["filters"] if f["field"] == "folder")
    assert folder_entry["options"] is None


def test_no_strategy_param_falls_back_to_the_settings_default():
    """Regression guard for the Search Configuration settings feature: the
    frontend never sends `strategy` today, so RetrievalConfig.search_mode is
    what actually decides Search's dense/sparse/hybrid behavior -- this must
    not silently stay hardcoded to HYBRID once that setting exists."""
    service = FakeSearchService()
    app = FastAPI()
    app.include_router(router)

    class SparseDefault(FakeRetrievalConfig):
        search_mode = SearchStrategy.SPARSE

    app.state.retrieval_config = SparseDefault()
    app.dependency_overrides[get_search_service] = lambda: service
    app.dependency_overrides[get_metadata_db] = lambda: FakeMetadataDB()
    resp = TestClient(app).get("/search", params={"q": "hello"})

    assert resp.status_code == 200
    assert service.last_query.strategy == SearchStrategy.SPARSE


def test_explicit_strategy_param_overrides_the_settings_default():
    service = FakeSearchService()
    resp = _client(service).get("/search", params={"q": "hello", "strategy": "dense"})
    assert resp.status_code == 200
    assert service.last_query.strategy == SearchStrategy.DENSE
