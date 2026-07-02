from pathlib import Path

from langchain_core.documents import Document

from .extractor_registry import ExtractorRegistry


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
