from pathlib import Path

from langchain_core.documents import Document

from omnifile.modules.extractor.infrastructure.extractor import (
    PDFExtractor,
    DOCXExtractor,
    PPTExtractor,
    TextExtractor,
)

# REVIEW FIX (#7): map each extension directly to an extractor instance.
# The old two-step lookup went ".pdf" -> "PDFExtractor" (a class-name string) ->
# EXTRACTOR_IMPLEMENTATIONS["PDFExtractor"] -> None, so every file raised ValueError.
# REVIEW FIX (#9): register the plain-text extractor so the .txt/.md/.csv files the
# discoverer whitelists are actually extractable end-to-end (they raised ValueError before).
_TEXT_EXTRACTOR = TextExtractor()
EXTRACTORS = {
    ".pdf": PDFExtractor(),
    ".docx": DOCXExtractor(),
    ".ppt": PPTExtractor(),
    ".pptx": PPTExtractor(),
    ".txt": _TEXT_EXTRACTOR,
    ".md": _TEXT_EXTRACTOR,
    ".csv": _TEXT_EXTRACTOR,
}


def _strip_nul(text: str) -> str:
    """Remove NUL (0x00) bytes from extracted text.

    PostgreSQL ``text`` columns cannot store a NUL byte -- an insert carrying one
    raises ``psycopg.DataError`` and, because chunk inserts run via
    ``executemany`` (psycopg pipeline mode), aborts the whole pipeline. Real
    corpora contain stray NULs (e.g. BEIR/nfcorpus documents), so scrub them here
    at the extraction boundary -- before chunking, so chunk offsets stay
    consistent with the stored text -- rather than letting the document fail to
    index. NUL carries no textual meaning; every other control character is left
    untouched. This is a no-op string for the overwhelming majority of files.
    """
    return text.replace("\x00", "") if text and "\x00" in text else text


class ExtractionOrchestrator:

    def _get_extractor(self, path: Path):
        extension = path.suffix.lower()
        extractor = EXTRACTORS.get(extension)

        if extractor is None:
            raise ValueError(f"No extractor registered for '{extension}'.")

        return extractor

    def extract(self, path: Path):
        extractor = self._get_extractor(path)
        documents = extractor.extract(path)
        for document in documents:
            if document.page_content:
                document.page_content = _strip_nul(document.page_content)
        return documents

    def extract_images(self, path: Path):
        """Dispatch to the file's extractor for its embedded images (empty for
        formats that carry none)."""
        extractor = self._get_extractor(path)
        return extractor.extract_images(path)
