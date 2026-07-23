import logging
from pathlib import Path

import docx2txt
import pymupdf
from langchain_core.documents import Document
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from omnifile.modules.extractor.contracts.extractor import Extractor, ExtractedImage

logger = logging.getLogger(__name__)


class PPTExtractor(Extractor):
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

    def extract_images(self, path: Path) -> list[ExtractedImage]:
        presentation = Presentation(str(path))
        images: list[ExtractedImage] = []
        index = 0
        for slide_number, slide in enumerate(presentation.slides, start=1):
            for shape in slide.shapes:
                if shape.shape_type != MSO_SHAPE_TYPE.PICTURE:
                    continue
                try:
                    picture = shape.image
                except (AttributeError, ValueError):  # not a raster picture
                    continue
                images.append(
                    ExtractedImage(
                        image_index=index,
                        data=picture.blob,
                        ext=(picture.ext or "png").lower(),
                        page_number=slide_number,
                    )
                )
                index += 1
        return images


class PDFExtractor(Extractor):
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

    def extract_images(self, path: Path) -> list[ExtractedImage]:
        """Pull each embedded raster image once, tagged with the page it first
        appears on. The same xref can be referenced from several pages; we emit
        it once (first occurrence) so an image is not analysed repeatedly."""
        images: list[ExtractedImage] = []
        seen_xrefs: set[int] = set()
        index = 0
        with pymupdf.open(str(path)) as pdf:
            for page_number in range(pdf.page_count):
                page = pdf.load_page(page_number)
                for img in page.get_images(full=True):
                    xref = img[0]
                    if xref in seen_xrefs:
                        continue
                    seen_xrefs.add(xref)
                    try:
                        base = pdf.extract_image(xref)
                    except Exception:  # noqa: BLE001 - skip an unreadable image
                        logger.warning("Could not extract image xref %s from %s", xref, path)
                        continue
                    data = base.get("image")
                    if not data:
                        continue
                    images.append(
                        ExtractedImage(
                            image_index=index,
                            data=data,
                            ext=(base.get("ext") or "png").lower(),
                            page_number=page_number + 1,
                        )
                    )
                    index += 1
        return images


class DOCXExtractor(Extractor):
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
    def extract(self, path: Path) -> list[Document]:
        text = path.read_text(encoding="utf-8", errors="ignore").strip()
        if not text:
            return []

        return [Document(page_content=text, metadata={"source": str(path)})]
