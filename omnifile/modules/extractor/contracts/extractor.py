from ast import List
from pathlib import Path
from abc import ABC, abstractmethod
from langchain_core.documents import Document

class Extractor(ABC):

    @abstractmethod
    def extract(self, path: Path) -> list[Document]:
        """Extracts information from the given file and returns it as a list of Document objects."""
        pass