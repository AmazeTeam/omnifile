from pathlib import Path

from omnifile.modules.extractors.contracts.extractor import Extractor


class ExtractorRegistry:
    """Stores the mapping between file extensions and their extractors."""

    def __init__(self) -> None:
        self._extractors: dict[str, Extractor] = {}

    def register(self, extractor: Extractor, extensions: list[str]) -> None:
        """
        Register an extractor for one or more file extensions.

        Example:
            registry.register(PDFExtractor(), [".pdf"])
            registry.register(PPTExtractor(), [".ppt", ".pptx"])
        """
        for extension in extensions:
            self._extractors[extension.lower()] = extractor

    def get(self, path: Path) -> Extractor:
        extension = path.suffix.lower()

        try:
            return self._extractors[extension]
        except KeyError:
            raise ValueError(f"No extractor registered for '{extension}'.")