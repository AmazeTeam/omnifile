from .. import *
from langchain_community.document_loaders import Docx2txtLoader

class DOCXExtractor(Extractor):
    def __init__(self):
        super().__init__()

    def extract(self, path: Path) -> str:
        return Docx2txtLoader(path).load()