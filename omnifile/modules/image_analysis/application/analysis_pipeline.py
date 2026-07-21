"""
Orchestrates one image through preprocessing, classification, and analysis.

Purpose:
    Runs an image through the configured ImagePreprocessor, ImageClassifier,
    and ImageAnalyzers, then assembles their independent results into one
    ImageAnalysisResult. Analyzers never see each other's output -- each is
    called once, in isolation, and this is the only place their results are
    combined (mirrors metadata_storage/domain/mappers.py combining
    BasicMetadata + InferredMetadata into MetadataRecord).

Depends on (existing components):
    - image_analysis.contracts.preprocessing.ImagePreprocessor
    - image_analysis.contracts.analyzer.ImageAnalyzer
    - image_analysis.domain.image_classifier.ImageClassifier
    - modules/shared/schemas.py (ImageContext, ImageAnalysisResult, ...)

Called by:
    - image_analysis.application.analysis_service.AnalysisService
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from omnifile.modules.shared.schemas import ImageAnalysisResult

if TYPE_CHECKING:
    from PIL import Image

    from omnifile.modules.image_analysis.contracts.analyzer import ImageAnalyzer
    from omnifile.modules.image_analysis.contracts.preprocessing import ImagePreprocessor
    from omnifile.modules.image_analysis.domain.image_classifier import ImageClassifier
    from omnifile.modules.shared.schemas import (
        CaptionResult,
        ImageContext,
        OCRResult,
        ObjectDetectionResult,
        SceneResult,
    )


class AnalysisPipeline:
    """
    Responsibility:
        Preprocess -> classify -> run each configured analyzer -> assemble one
        ImageAnalysisResult. Each analyzer slot is optional so the pipeline
        keeps working as analyzers are added/implemented incrementally.

    Collaborators:
        ImagePreprocessor; ImageClassifier; up to one ImageAnalyzer per concern
        (caption, OCR, object detection, scene).

    Expected lifecycle:
        Long-lived; constructed once by the factory and reused across images.
    """

    def __init__(
        self,
        classifier: "ImageClassifier",
        preprocessor: "Optional[ImagePreprocessor]" = None,
        caption_analyzer: "Optional[ImageAnalyzer[CaptionResult]]" = None,
        ocr_analyzer: "Optional[ImageAnalyzer[OCRResult]]" = None,
        object_detection_analyzer: "Optional[ImageAnalyzer[ObjectDetectionResult]]" = None,
        scene_analyzer: "Optional[ImageAnalyzer[SceneResult]]" = None,
    ) -> None:
        self._classifier = classifier
        self._preprocessor = preprocessor
        self._caption_analyzer = caption_analyzer
        self._ocr_analyzer = ocr_analyzer
        self._object_detection_analyzer = object_detection_analyzer
        self._scene_analyzer = scene_analyzer

    def analyze(self, image: "Image.Image", context: "ImageContext") -> ImageAnalysisResult:
        """Run one image through the full pipeline and return its combined result."""
        prepared = self._preprocessor.preprocess(image) if self._preprocessor else image
        image_type = self._classifier.classify(prepared, context)

        caption = self._caption_analyzer.analyze(prepared, context) if self._caption_analyzer else None
        ocr = self._ocr_analyzer.analyze(prepared, context) if self._ocr_analyzer else None
        objects = self._object_detection_analyzer.analyze(prepared, context) if self._object_detection_analyzer else None
        scene = self._scene_analyzer.analyze(prepared, context) if self._scene_analyzer else None

        return ImageAnalysisResult(
            context=context,
            image_type=image_type,
            caption=caption.caption if caption else None,
            ocr_text=ocr.text if ocr else None,
            detected_objects=objects.labels if objects else [],
            scene=scene.scene if scene else None,
        )
