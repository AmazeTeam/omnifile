from .. import *
from langchain_community.document_loaders import UnstructuredPowerPointLoader
class PPTExtractor(Extractor):
    def __init__(self):
        super().__init__()

    def extract(self, path: Path) -> str:
        return UnstructuredPowerPointLoader(path).load()