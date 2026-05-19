# factory/extractor_factory.py

class ExtractorFactory:

    @classmethod
    def get_extractor(cls, extension: str):

        extension = extension.lower()

        if extension == ".txt":
            ## first stage

            from implementations.txt_extractor import TxtExtractor
            return TxtExtractor()

        elif extension == ".pdf":

            from implementations.pdf_extractor import PdfExtractor
            return PdfExtractor()

        elif extension == ".docx":

            from implementations.docx_extractor import DocxExtractor
            return DocxExtractor()

        elif extension == ".csv":

            from implementations.csv_extractor import CsvExtractor
            return CsvExtractor()

        else:
            raise ValueError(
                f"Unsupported file type: {extension}"
            )