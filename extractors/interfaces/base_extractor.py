from abc import ABC, abstractmethod

class BaseExtractor(ABC):

    @abstractmethod
    def extract(self, file_path: str) -> str:
        pass


# interfaces/base_extractor.py

from abc import ABC, abstractmethod
from models.extraction_result import ExtractionResult


class BaseExtractor(ABC):

    @abstractmethod
    def extract(self, file_path: str) -> ExtractionResult:
        pass