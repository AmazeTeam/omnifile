from __future__ import annotations

from pathlib import Path

import pytest
from langchain_core.documents import Document

from omnifile.modules.extractor.contracts.extractor import Extractor
from omnifile.modules.extractor.infrastructure import extractor as extractor_module


class FakePDFPage:
    def __init__(self, text: str) -> None:
        self._text = text

    def get_text(self) -> str:
        return self._text


class FakePDFDoc:
    def __init__(self, pages: list[str]) -> None:
        self._pages = [FakePDFPage(page) for page in pages]
        self.page_count = len(self._pages)

    def __enter__(self) -> FakePDFDoc:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def load_page(self, index: int) -> FakePDFPage:
        return self._pages[index]


class FakePPTShape:
    def __init__(self, text: str) -> None:
        self.text = text


class FakePPTSlide:
    def __init__(self, texts: list[str]) -> None:
        self.shapes = [FakePPTShape(text) for text in texts]


class FakePresentation:
    def __init__(self, slides: list[list[str]]) -> None:
        self.slides = [FakePPTSlide(slide) for slide in slides]


class Fakepymupdf:
    def __init__(self, doc: FakePDFDoc) -> None:
        self._doc = doc

    def open(self, path: str) -> FakePDFDoc:
        return self._doc


def test_extractor_base_class_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        Extractor()


def test_pdf_extractor_reads_each_page(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake_doc = FakePDFDoc(["first page", "second page"])

    monkeypatch.setattr(extractor_module, "pymupdf", Fakepymupdf(fake_doc))

    extractor = extractor_module.PDFExtractor()
    result = extractor.extract(tmp_path / "report.pdf")

    assert result == [
        Document(page_content="first page", metadata={"source": str(tmp_path / "report.pdf"), "page": 1}),
        Document(page_content="second page", metadata={"source": str(tmp_path / "report.pdf"), "page": 2}),
    ]


def test_pdf_extractor_skips_blank_pages(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake_doc = FakePDFDoc(["", "  "])

    monkeypatch.setattr(extractor_module, "pymupdf", Fakepymupdf(fake_doc))

    extractor = extractor_module.PDFExtractor()
    result = extractor.extract(tmp_path / "empty.pdf")

    assert result == []


def test_docx_extractor_returns_document_when_text_exists(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(extractor_module.docx2txt, "process", lambda path: "hello world")

    extractor = extractor_module.DOCXExtractor()
    result = extractor.extract(tmp_path / "notes.docx")

    assert result == [
        Document(page_content="hello world", metadata={"source": str(tmp_path / "notes.docx")})
    ]


def test_docx_extractor_returns_empty_list_when_text_is_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(extractor_module.docx2txt, "process", lambda path: "")

    extractor = extractor_module.DOCXExtractor()
    result = extractor.extract(tmp_path / "empty.docx")

    assert result == []


def test_ppt_extractor_returns_one_document_per_textful_slide(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        extractor_module,
        "Presentation",
        lambda path: FakePresentation([["title", "subtitle"], [], ["closing"]]),
    )

    extractor = extractor_module.PPTExtractor()
    result = extractor.extract(tmp_path / "slides.pptx")

    assert result == [
        Document(
            page_content="title\nsubtitle",
            metadata={"source": str(tmp_path / "slides.pptx"), "slide": 1},
        ),
        Document(
            page_content="closing",
            metadata={"source": str(tmp_path / "slides.pptx"), "slide": 3},
        ),
    ]


def test_ppt_extractor_skips_slides_without_text(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(extractor_module, "Presentation", lambda path: FakePresentation([[], [" "]])
    )

    extractor = extractor_module.PPTExtractor()
    result = extractor.extract(tmp_path / "blank.pptx")

    assert result == []
