"""
Contract implemented by image preprocessing strategies.

Preprocessors prepare raw images for downstream analysis without
performing any semantic understanding.
"""

from abc import ABC, abstractmethod
from PIL import Image


class ImagePreprocessor(ABC):

    @abstractmethod
    def preprocess(
        self,
        image: Image.Image,
    ) -> Image.Image:
        """
        Returns a normalized image suitable for analysis.
        """
        raise NotImplementedError
