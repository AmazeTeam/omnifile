"""SearchTool: the chat agent's read-only retrieval tool.

Verifies it wraps RagAnswerer.retrieve() faithfully -- passages in content,
sources in payload -- and never calls the LLM to synthesize an answer (no
generate()/stream() call recorded on the fake LLM at all)."""
from __future__ import annotations

from typing import Iterator

from omnifile.modules.agentic.tools.search_tool import SearchTool
from omnifile.modules.conversation.contracts.chat_store import ChatStore
from omnifile.modules.generation.application.rag_answerer import RagAnswerer
from omnifile.modules.generation.contracts.llm_client import LLMClient
from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
from omnifile.modules.retrieval.contracts.search_interface import ISearchService
from omnifile.modules.shared.schemas import (
    Answer,
    BasicMetadata,
    Delta,
    LLMCapabilities,
    MetadataRecord,
    Query,
    SearchResult,
)


class _FakeLLM(LLMClient):
    def __init__(self, max_context: int = 6000) -> None:
        self._max_context = max_context
        self.generate_calls = 0

    @property
    def capabilities(self) -> LLMCapabilities:
        return LLMCapabilities(max_context=self._max_context)

    def generate(self, messages, tools=None) -> Answer:
        self.generate_calls += 1
        return Answer(text="should not be called by SearchTool")

    def stream(self, messages) -> Iterator[Delta]:
        raise AssertionError("SearchTool must never stream an answer")


class _FakeSearch(ISearchService):
    def __init__(self, results: list[SearchResult]) -> None:
        self._results = results
        self.last_query: Query | None = None

    def search(self, query: Query) -> list[SearchResult]:
        self.last_query = query
        return list(self._results)

    def refresh(self) -> None:
        return None


class _FakeMetadataDB(MetadataDB):
    def upsert_basic(self, job_id, metadata) -> None: ...
    def upsert_inferred(self, job_id, metadata) -> None: ...
    def exists(self, job_id: str) -> bool:
        return True

    def delete_by_job_id(self, job_id: str) -> bool:
        return False

    def get_by_job_id(self, job_id: str) -> MetadataRecord | None:
        basic = BasicMetadata(
            path=None, name=None, extension=None, size_bytes=None,
            created_at=None, last_modified=None,
        )
        return MetadataRecord(job_id=job_id, basic=basic, inferred=None,
                              created_at=None, updated_at=None)

    def list_job_ids_by_path_prefix(self, prefix: str) -> list[str]:
        return []


def _result(job_id: str = "job-a", text: str = "Invoice total: $500") -> SearchResult:
    return SearchResult(
        vector_id=1, job_id=job_id, chunk_index=0, text=text, score=0.9, rank=1,
    )


def test_run_returns_passages_without_calling_the_llm():
    llm = _FakeLLM()
    rag = RagAnswerer(_FakeSearch([_result()]), llm, _FakeMetadataDB())
    tool = SearchTool(rag)

    result = tool.run(query="what's the invoice total")

    assert "Invoice total: $500" in result.content
    assert llm.generate_calls == 0


def test_run_payload_carries_the_source_pool():
    rag = RagAnswerer(_FakeSearch([_result(job_id="job-a")]), _FakeLLM(), _FakeMetadataDB())
    tool = SearchTool(rag)

    result = tool.run(query="invoices")

    sources = result.payload["sources"]
    assert list(sources.keys()) == ["1"]
    assert sources["1"]["job_id"] == "job-a"
    assert sources["1"]["marker"] == "1"


def test_run_with_no_results_returns_a_refusal_style_content_and_empty_sources():
    rag = RagAnswerer(_FakeSearch([]), _FakeLLM(), _FakeMetadataDB())
    tool = SearchTool(rag)

    result = tool.run(query="anything")

    assert result.payload["sources"] == {}
    assert result.content  # refusal text, non-empty


def test_scope_job_ids_are_forwarded_to_the_search_query():
    search = _FakeSearch([_result()])
    rag = RagAnswerer(search, _FakeLLM(), _FakeMetadataDB())
    tool = SearchTool(rag, scope_job_ids=["job-a", "job-b"])

    tool.run(query="scoped question")

    assert search.last_query.job_ids == ["job-a", "job-b"]


def test_search_mode_setting_reaches_the_search_query():
    """RagAnswerer forwards RetrievalConfig.search_mode into every Query it
    builds -- the same live-mutated instance Settings edits in place (see
    apps/api/routes/settings.py), so a search_mode change reaches SearchTool
    (and therefore Ask) without a service rebuild, same as it already
    reaches GET /search."""
    from omnifile.config.retrieval import RetrievalConfig
    from omnifile.modules.shared.schemas import SearchStrategy

    search = _FakeSearch([_result()])
    config = RetrievalConfig(search_mode=SearchStrategy.SPARSE)
    rag = RagAnswerer(search, _FakeLLM(), _FakeMetadataDB(), retrieval_config=config)
    tool = SearchTool(rag)

    tool.run(query="a keyword-heavy question")

    assert search.last_query.strategy == SearchStrategy.SPARSE


def test_no_retrieval_config_keeps_the_querys_own_default():
    """A RagAnswerer built without a RetrievalConfig (every existing test
    above, and any caller yet to be updated) must not silently start sending
    a strategy override -- Query.strategy's own HYBRID default keeps
    deciding, exactly as before this setting existed."""
    from omnifile.modules.shared.schemas import SearchStrategy

    search = _FakeSearch([_result()])
    rag = RagAnswerer(search, _FakeLLM(), _FakeMetadataDB())
    tool = SearchTool(rag)

    tool.run(query="anything")

    assert search.last_query.strategy == SearchStrategy.HYBRID


def test_definition_matches_the_shape_the_llm_needs():
    tool = SearchTool(RagAnswerer(_FakeSearch([]), _FakeLLM(), _FakeMetadataDB()))
    definition = tool.definition()
    assert definition.name == "search"
    assert "query" in definition.parameters["properties"]


def test_definition_offers_filters_from_the_registry_excluding_source_type():
    tool = SearchTool(RagAnswerer(_FakeSearch([]), _FakeLLM(), _FakeMetadataDB()))
    definition = tool.definition()

    field_enum = definition.parameters["properties"]["filters"]["items"]["properties"]["field"]["enum"]
    assert "extension" in field_enum
    assert "size_bytes" in field_enum
    assert "folder" in field_enum
    # Not offered: it can never actually run through Query.filters (see
    # filter_registry.py's module docstring) -- offering it would just set
    # the model up to hit a rejection every time it tried.
    assert "source_type" not in field_enum


def test_a_valid_filter_reaches_the_search_query():
    search = _FakeSearch([_result()])
    rag = RagAnswerer(search, _FakeLLM(), _FakeMetadataDB())
    tool = SearchTool(rag)

    tool.run(query="big pdfs", filters=[{"field": "extension", "operator": "in", "value": ["pdf"]}])

    assert search.last_query.filters is not None
    assert search.last_query.filters[0].field == "extension"
    assert search.last_query.filters[0].value == ["pdf"]


def test_a_datetime_filter_value_is_coerced_from_iso_string():
    search = _FakeSearch([_result()])
    rag = RagAnswerer(search, _FakeLLM(), _FakeMetadataDB())
    tool = SearchTool(rag)

    tool.run(
        query="recent files",
        filters=[{"field": "last_modified", "operator": "gte", "value": "2024-01-01"}],
    )

    from datetime import datetime

    assert search.last_query.filters[0].value == datetime.fromisoformat("2024-01-01")


def test_an_invalid_filter_field_does_not_run_the_search_and_explains_why():
    search = _FakeSearch([_result()])
    rag = RagAnswerer(search, _FakeLLM(), _FakeMetadataDB())
    tool = SearchTool(rag)

    result = tool.run(
        query="anything", filters=[{"field": "not_a_real_field", "operator": "eq", "value": "x"}]
    )

    assert search.last_query is None  # search never ran
    assert "Invalid filter" in result.content
    assert result.payload is None


def test_source_type_via_filters_is_rejected_not_silently_dropped():
    search = _FakeSearch([_result()])
    rag = RagAnswerer(search, _FakeLLM(), _FakeMetadataDB())
    tool = SearchTool(rag)

    result = tool.run(
        query="images", filters=[{"field": "source_type", "operator": "in", "value": ["image"]}]
    )

    assert search.last_query is None
    assert "Invalid filter" in result.content


def test_no_filters_means_no_filters_on_the_query():
    search = _FakeSearch([_result()])
    rag = RagAnswerer(search, _FakeLLM(), _FakeMetadataDB())
    tool = SearchTool(rag)

    tool.run(query="anything")

    assert search.last_query.filters is None
