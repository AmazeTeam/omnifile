"""Public ports for the retrieval layer."""
from __future__ import annotations

from abc import ABC, abstractmethod

from omnifile.modules.shared.schemas import Query, RetrievalCandidate, SearchResult


class IRetriever(ABC):
    """A single retrieval strategy returning ranked, unresolved candidates."""

    @abstractmethod
    def retrieve(
        self, query: str, top_k: int, allowed_vector_ids: set[int] | None = None
    ) -> list[RetrievalCandidate]:
        """Return up to top_k candidates ordered best-first.

        ``allowed_vector_ids``, when given, restricts candidates to that set
        -- applied by the retriever itself, before its own top_k slice (see
        Query.job_ids). None means unfiltered.
        """

    # Deliberately NOT abstract: a retriever that reads live from its store
    # (dense) is always current and correctly does nothing here. Only a
    # retriever holding a materialised copy of the corpus (BM25) overrides it.
    def refresh(self) -> None:
        """Rebuild any cached corpus. No-op unless the retriever caches."""
        return None


class ISearchService(ABC):
    """The stable entry point used by the API and the agentic layer."""

    @abstractmethod
    def search(self, query: Query) -> list[SearchResult]:
        """Run the query and return fully resolved, ranked results."""

    @abstractmethod
    def refresh(self) -> None:
        """Rebuild retriever caches. Call after an ingestion run."""
