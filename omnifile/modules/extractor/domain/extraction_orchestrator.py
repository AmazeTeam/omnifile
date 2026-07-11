from pathlib import Path

from langchain_core.documents import Document

from omnifile.modules.extractor.infrastructure.extractors import (
    PDFExtractor,
    DOCXExtractor,
    PPTExtractor,
)

# REVIEW FIX (#7): map each extension directly to an extractor instance.
# The old two-step lookup went ".pdf" -> "PDFExtractor" (a class-name string) ->
# EXTRACTOR_IMPLEMENTATIONS["PDFExtractor"] -> None, so every file raised ValueError.
EXTRACTORS = {
    ".pdf": PDFExtractor(),
    ".docx": DOCXExtractor(),
    ".ppt": PPTExtractor(),
    ".pptx": PPTExtractor(),
}


class ExtractionOrchestrator:

    def _get_extractor(self, path: Path):
        extension = path.suffix.lower()
        extractor = EXTRACTORS.get(extension)

        if extractor is None:
            raise ValueError(f"No extractor registered for '{extension}'.")

        return extractor

    def extract(self, path: Path):
        extractor = self._get_extractor(path)
        return extractor.extract(path)
