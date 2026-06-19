from .. import *
from langchain_community.document_loaders import PyMuPDFLoader

class PDFExtractor(Extractor):
    def __init__(self):
        super().__init__()

    def extract(self, path: Path) -> str:
        loader = PyMuPDFLoader(path)
        return loader.load()
