from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from langchain_core.documents import Document


@dataclass
class ExtractedImage:
    """One image pulled out of a document, with where it came from.

    ``data`` is the raw image bytes and ``ext`` its format (e.g. "png", "jpeg").
    The extraction stage writes the bytes to a scratch file and enqueues an
    image-analysis job carrying this provenance, so a later citation can point
    back to "image ``image_index``, page ``page_number``" of the source file.
    """

    image_index: int
    data: bytes
    ext: str
    page_number: int | None = None
    bounding_box: tuple[int, int, int, int] | None = None


class Extractor(ABC):

    @abstractmethod
    def extract(self, path: Path) -> list[Document]:
        """Extracts information from the given file and returns it as a list of Document objects."""
        pass

    def extract_images(self, path: Path) -> list[ExtractedImage]:
        """Extract embedded images from the file.

        Default: none. Extractors for formats that can embed images (PDF, PPTX)
        override this; text formats keep the empty default so image extraction
        is additive and never blocks text-only files.
        """
        return []
