"""
Thin façade the worker calls: opens an image file and runs it through the
AnalysisPipeline. Keeps image I/O out of the worker, the same way
ExtractionWorker never touches file handles itself -- that's the extractor's
job.

Depends on (existing components):
    - image_analysis.application.analysis_pipeline.AnalysisPipeline
    - modules/shared/schemas.py (ImageContext, ImageAnalysisResult)

Called by:
    - image_analysis.application.image_worker.ImageAnalysisWorker
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PIL import Image

if TYPE_CHECKING:
    from omnifile.modules.image_analysis.application.analysis_pipeline import AnalysisPipeline
    from omnifile.modules.shared.schemas import ImageAnalysisResult, ImageContext


class AnalysisService:
    """
    Responsibility:
        Open the image at context.image_path and run it through AnalysisPipeline.

    Collaborators:
        AnalysisPipeline.

    Expected lifecycle:
        Long-lived; constructed once by the factory and reused across images.
    """

    def __init__(self, pipeline: "AnalysisPipeline") -> None:
        self._pipeline = pipeline

    def analyze(self, context: "ImageContext") -> "ImageAnalysisResult":
        with Image.open(context.image_path) as image:
            return self._pipeline.analyze(image, context)
