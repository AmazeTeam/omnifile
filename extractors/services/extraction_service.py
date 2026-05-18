
from factory.extractor_factory import ExtractorFactory
from models.extraction_result import ExtractionResult

import os

class ExtractionService:

    def extract_file(self, file_path: str) -> ExtractionResult:

        extension = os.path.splitext(file_path)[1]

        extractor = ExtractorFactory.get_extractor(extension)

        result = extractor.extract(file_path)

        return result