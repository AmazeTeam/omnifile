from pathlib import Path

from omnifile.modules.extractor.contracts.extractor import Extractor
from omnifile.modules.config.common import SUPPORTED_EXTENSIONS

class ExtractionOrchestrator:

    def __init__(self):
        self._extractors = self._load_extractors()

    def _load_extractors(self):
        extractors = {}

        for cls in Extractor.__subclasses__():
            if not hasattr(cls, "file_type"):
                raise ValueError(
                    f"{cls.__name__} does not define 'file_type'."
                )

            extractors[cls.file_type] = cls()

        return extractors
    
    def _get_extractor(self, path: Path):
        extension = path.suffix.lower()

        file_type = SUPPORTED_EXTENSIONS.get(extension)

        if file_type is None:
            raise ValueError(
                f"Unsupported extension '{extension}'."
            )

        extractor = self._extractors.get(file_type)

        if extractor is None:
            raise ValueError(
                f"No extractor found for '{file_type}'."
            )

        return extractor
    
    def extract(self, path: Path):
        extractor = self._get_extractor(path)
        return extractor.extract(path)
