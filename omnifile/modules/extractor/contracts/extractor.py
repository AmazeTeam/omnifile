from pathlib import Path
from abc import ABC, abstractmethod
from langchain_core.documents import Document
from typing import ClassVar


class Extractor(ABC):
    filetype : ClassVar[str]

    @abstractmethod
    def extract(self, path: Path) -> list[Document]:
        """Extracts information from the given file and returns it as a list of Document objects."""
        pass