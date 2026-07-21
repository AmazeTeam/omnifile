"""
Contract implemented by every image analyzer.

Each analyzer extracts one specific kind of information from an image,
such as OCR text, captions, object detection, or scene recognition.
"""

from abc import ABC, abstractmethod
from PIL import Image

from omnifile.modules.shared.schemas import ( ImageAnalysisResult,)


class ImageAnalyzer(ABC):

    @abstractmethod
    def analyze(
        self,
        image: Image.Image,
        result: ImageAnalysisResult,
    ) -> None:
        """
        Updates the supplied ImageAnalysisResult with newly extracted
        information.
        """
        raise NotImplementedError