from pathlib import Path

import docx2txt
import pymupdf
from langchain_core.documents import Document
from pptx import Presentation
from omnifile.modules.extractor.contracts.extractor import Extractor

class PptExtractor(Extractor):
    filetype = "ppt"

    def __init__(self):
        super().__init__()

    def extract(self, path: Path) -> list[Document]:
        presentation = Presentation(str(path))
        documents: list[Document] = []

        for slide_number, slide in enumerate(presentation.slides, start=1):
            text_parts = []
            for shape in slide.shapes:
                text = getattr(shape, "text", None)
                if not isinstance(text, str):
                    continue
                text = text.strip()
                if text:
                    text_parts.append(text)

            if text_parts:
                documents.append(
                    Document(
                        page_content="\n".join(text_parts),
                        metadata={"source": str(path), "slide": slide_number},
                    )
                )

        return documents


class PdfExtractor(Extractor):
    filetype = "pdf"

    def __init__(self):
        super().__init__()

    def extract(self, path: Path) -> list[Document]:
        documents: list[Document] = []
        with pymupdf.open(str(path)) as pdf:
            for page_number in range(pdf.page_count):
                page = pdf.load_page(page_number)
                text = page.get_text().strip()
                if text:
                    documents.append(
                        Document(
                            page_content=text,
                            metadata={"source": str(path), "page": page_number + 1},
                        )
                    )
        return documents
    

class DocxExtractor(Extractor):
    filetype = "docx"

    def __init__(self):
        super().__init__()

    def extract(self, path: Path) -> list[Document]:
        text = docx2txt.process(str(path))
        if not text:
            return []

        return [
            Document(
                page_content=text.strip(),
                metadata={"source": str(path)},
            )
        ]


# REVIEW FIX (#9): plain-text extractor so discovered .txt/.md/.csv files aren't rejected at extraction
class TextExtractor(Extractor):
    filetype = "text"

    def __init__(self):
        super().__init__()

    def extract(self, path: Path) -> list[Document]:
        text = path.read_text(encoding="utf-8", errors="ignore").strip()
        if not text:
            return []

        return [Document(page_content=text, metadata={"source": str(path)})]
