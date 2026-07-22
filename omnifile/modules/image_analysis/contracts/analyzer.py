"""
Contract implemented by every image analyzer.

Each analyzer extracts one specific kind of information from an image
(OCR text, a caption, detected objects, a scene label, ...) and returns
its own result -- it never reads or mutates another analyzer's output.
"""

from abc import ABC, abstractmethod
from typing import Generic, TypeVar

from PIL import Image

from omnifile.modules.shared.schemas import ImageContext

TResult = TypeVar("TResult")


class ImageAnalyzer(ABC, Generic[TResult]):

    @abstractmethod
    def analyze(
        self,
        image: Image.Image,
        context: ImageContext,
    ) -> TResult:
        """
        Extracts this analyzer's specific kind of information from the image.
        """
        raise NotImplementedError
