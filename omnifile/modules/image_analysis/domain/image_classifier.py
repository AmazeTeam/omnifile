"""
Decides the ImageType category for an image (photo, screenshot, chart,
diagram, table, logo, ...). Dispatch logic only -- analogous to
ExtractionOrchestrator picking an extractor by file type -- not a data
holder for analysis results.
"""

from PIL import Image

from omnifile.modules.shared.schemas import ImageContext, ImageType


class ImageClassifier:

    def classify(self, image: Image.Image, context: ImageContext) -> ImageType:
        raise NotImplementedError
