from pathlib import Path

from langchain_core.documents import Document

from omnifile.modules.config.common import SUPPORTED_EXTENSIONS
from omnifile.modules.extractor.infrastructure.extractors import (
    PDFExtractor,
    DOCXExtractor,
    PPTExtractor,
)

EXTRACTOR_IMPLEMENTATIONS = {
    "pdf": PDFExtractor(),
    "docx": DOCXExtractor(),
    "ppt": PPTExtractor(),
}
class ExtractionOrchestrator:

    def _get_extractor(self, path: Path):
        extension = path.suffix.lower()

        key = SUPPORTED_EXTENSIONS.get(extension)
        extractor = EXTRACTOR_IMPLEMENTATIONS.get(key)

        if extractor is None:
            raise ValueError(f"No extractor registered for '{extension}'.")

        return extractor



    def extract(self, path: Path):
        extractor = self._get_extractor(path)
        return extractor.extract(path)
