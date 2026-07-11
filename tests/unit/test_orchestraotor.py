from pathlib import Path

import pytest
from langchain_core.documents import Document

from omnifile.modules.extractor.domain.extraction_orchestrator import ExtractionOrchestrator
from omnifile.modules.extractor.infrastructure.extractors import (
    PDFExtractor,
    DOCXExtractor,
    PPTExtractor,
)


@pytest.fixture
def orchestrator():
    return ExtractionOrchestrator()


# REVIEW FIX (#7): exercise the REAL extension->extractor registry. The old autouse
# fixture monkeypatched both registries into agreement, hiding the production bug.
def test_get_extractor_maps_real_extensions(orchestrator):
    assert isinstance(orchestrator._get_extractor(Path("a.pdf")), PDFExtractor)
    assert isinstance(orchestrator._get_extractor(Path("a.docx")), DOCXExtractor)
    assert isinstance(orchestrator._get_extractor(Path("a.ppt")), PPTExtractor)
    assert isinstance(orchestrator._get_extractor(Path("a.pptx")), PPTExtractor)


def test_extract_delegates_to_selected_extractor(orchestrator, monkeypatch):
    # stub ONLY the chosen extractor's file I/O, not the mapping
    extractor = orchestrator._get_extractor(Path("a.pdf"))
    monkeypatch.setattr(
        extractor,
        "extract",
        lambda path: [Document(page_content="Test content", metadata={"source": str(path)})],
    )
    documents = orchestrator.extract(Path("a.pdf"))
    assert len(documents) == 1
    assert documents[0].page_content == "Test content"
    assert documents[0].metadata["source"] == "a.pdf"


def test_extract_raises_for_unknown_extension(orchestrator):
    with pytest.raises(ValueError):
        orchestrator.extract(Path("file.xyz"))
