from pathlib import Path

import pytest
from langchain_core.documents import Document

from omnifile.modules.extractor.contracts.extractor import Extractor
from omnifile.modules.extractor.domain import extraction_orchestrator
from omnifile.modules.extractor.domain.extraction_orchestrator import (
    ExtractionOrchestrator,
)


class FakePdfExtractor(Extractor):
    file_type = "pdf"

    def extract(self, path: Path) -> list[Document]:
        return [
            Document(
                page_content="PDF content",
                metadata={"source": str(path)},
            )
        ]


class FakeDocxExtractor(Extractor):
    file_type = "docx"

    def extract(self, path: Path) -> list[Document]:
        return [
            Document(
                page_content="DOCX content",
                metadata={"source": str(path)},
            )
        ]


@pytest.fixture(autouse=True)
def patch_supported_extensions(monkeypatch):
    monkeypatch.setattr(
        extraction_orchestrator,
        "SUPPORTED_EXTENSIONS",
        {
            ".pdf": "pdf",
            ".docx": "docx",
        },
    )

def test_load_extractors(monkeypatch):
    monkeypatch.setattr(
        Extractor,
        "__subclasses__",
        lambda: [FakePdfExtractor, FakeDocxExtractor],
    )

    orchestrator = ExtractionOrchestrator()

    assert "pdf" in orchestrator._extractors
    assert "docx" in orchestrator._extractors

    assert isinstance(
        orchestrator._extractors["pdf"],
        FakePdfExtractor,
    )

    assert isinstance(
        orchestrator._extractors["docx"],
        FakeDocxExtractor,
    )

def test_get_extractor_returns_correct_one(monkeypatch):
    monkeypatch.setattr(
        Extractor,
        "__subclasses__",
        lambda: [FakePdfExtractor],
    )

    orchestrator = ExtractionOrchestrator()

    extractor = orchestrator._get_extractor(Path("file.pdf"))

    assert isinstance(extractor, FakePdfExtractor)

def test_extract_returns_documents(monkeypatch):
    monkeypatch.setattr(
        Extractor,
        "__subclasses__",
        lambda: [FakePdfExtractor],
    )

    orchestrator = ExtractionOrchestrator()

    docs = orchestrator.extract(Path("file.pdf"))

    assert len(docs) == 1
    assert docs[0].page_content == "PDF content"
    assert docs[0].metadata["source"] == "file.pdf"

def test_unknown_extension_raises(monkeypatch):
    monkeypatch.setattr(
        Extractor,
        "__subclasses__",
        lambda: [FakePdfExtractor],
    )

    orchestrator = ExtractionOrchestrator()

    with pytest.raises(ValueError, match="Unsupported"):
        orchestrator.extract(Path("file.xyz"))

def test_missing_extractor_raises(monkeypatch):
    monkeypatch.setattr(
        Extractor,
        "__subclasses__",
        lambda: [],
    )

    orchestrator = ExtractionOrchestrator()

    with pytest.raises(ValueError):
        orchestrator.extract(Path("file.pdf"))

def test_extension_is_case_insensitive(monkeypatch):
    monkeypatch.setattr(
        Extractor,
        "__subclasses__",
        lambda: [FakePdfExtractor],
    )

    orchestrator = ExtractionOrchestrator()

    docs = orchestrator.extract(Path("REPORT.PDF"))

    assert docs[0].page_content == "PDF content"


def test_no_extractors_loaded(monkeypatch):
    monkeypatch.setattr(
        Extractor,
        "__subclasses__",
        lambda: [],
    )

    orchestrator = ExtractionOrchestrator()

    assert orchestrator._extractors == {}