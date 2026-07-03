from pathlib import Path

import pytest
from langchain_core.documents import Document

from omnifile.modules.extractor.domain import extraction_orchestrator
from omnifile.modules.extractor.domain.extraction_orchestrator import (
    ExtractionOrchestrator,
)


class FakeExtractor:
    def extract(self, path: Path) -> list[Document]:
        return [
            Document(
                page_content="Test content",
                metadata={"source": str(path)},
            )
        ]


@pytest.fixture
def orchestrator():
    return ExtractionOrchestrator()


@pytest.fixture(autouse=True)
def patch_registry(monkeypatch):
    monkeypatch.setattr(
        extraction_orchestrator,
        "SUPPORTED_EXTENSIONS",
        {
            ".txt": "text",
            ".pdf": "pdf",
        },
    )

    monkeypatch.setattr(
        extraction_orchestrator,
        "EXTRACTOR_IMPLEMENTATIONS",
        {
            "text": FakeExtractor(),
            "pdf": FakeExtractor(),
        },
    )


def test_get_extractor_returns_correct_extractor(orchestrator):
    extractor = orchestrator._get_extractor(Path("file.txt"))

    assert isinstance(extractor, FakeExtractor)


def test_extract_returns_documents(orchestrator):
    documents = orchestrator.extract(Path("file.txt"))

    assert len(documents) == 1
    assert documents[0].page_content == "Test content"
    assert documents[0].metadata["source"] == "file.txt"


def test_extract_raises_for_unknown_extension(orchestrator):
    with pytest.raises(ValueError):
        orchestrator.extract(Path("file.xyz"))