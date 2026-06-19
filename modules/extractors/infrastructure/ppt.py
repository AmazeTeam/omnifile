from .. import *

class PPTExtractor(Extractor):
    def __init__(self):
        super().__init__()

    def extract(self, path: Path) -> str:
        ...