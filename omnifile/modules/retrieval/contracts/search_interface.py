"""Public ports for the retrieval layer."""
from __future__ import annotations

from abc import ABC, abstractmethod

from omnifile.modules.shared.schemas import Query, RetrievalCandidate, SearchResult


class IRetriever(ABC):
    """A single retrieval strategy returning ranked, unresolved candidates."""

    @abstractmethod
    def retrieve(self, query: str, top_k: int) -> list[RetrievalCandidate]:
        """Return up to top_k candidates ordered best-first."""

    # Deliberately NOT abstract: a retriever that reads live from its store
    # (dense/FAISS) is always current and correctly does nothing here. Only a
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
