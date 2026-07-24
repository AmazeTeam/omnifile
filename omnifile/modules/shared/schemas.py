# REVIEW FIX (#6/#3): use stdlib dataclasses; drop shadowed datetime import & attrs dependency
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from enum import Enum


# REVIEW FIX (#18): shared job-status vocabulary matching the documented pipeline state machine
class JobStatus(str, Enum):
    QUEUED_EXTRACT = "queued_extract"
    EXTRACTING = "extracting"
    # Scaffolding for the (not-yet-wired) image analysis stage -- nothing sets
    # a job to these statuses yet. See modules/image_analysis/.
    QUEUED_ANALYZE_IMAGE = "queued_analyze_image"
    ANALYZING_IMAGE = "analyzing_image"
    QUEUED_EMBED = "queued_embed"
    EMBEDDING = "embedding"
    QUEUED_STORE = "queued_store"
    STORING = "storing"
    DONE = "done"
    FAILED = "failed"


# REVIEW FIX (post-merge): consumers import BasicMetadata; a branch rename to FileMetadata broke them
@dataclass
class BasicMetadata:
    path: Path
    name: str | None
    extension: str | None
    size_bytes: int | None
    created_at: datetime | None
    last_modified: datetime | None


@dataclass
class ChunkData:
    job_id: str
    chunk_index: int
    text: str
    start_offset: int
    end_offset: int
    # Set by the caller (ExtractionWorker), not IChunker itself: a chunker
    # only ever sees one page/slide's text at a time, so it has no concept of
    # which page that is -- see stage_workers.py.
    page_number: int | None = None
    # Set by IChunker when it detects a structural marker (e.g. a markdown
    # heading) preceding this chunk; None when no such marker was found.
    section_title: str | None = None


@dataclass
class InferredMetadata:
    title: str | None
    author: str | None
    page_count: int | None
    language: str | None
    summary: str | None


# ── Permanent-store records ───────────────────────────────────────────────
# What the durable stores read back, as opposed to the in-flight shapes above.


@dataclass
class MetadataRecord:
    """A file's combined permanent metadata (one row per file)."""

    job_id: str
    basic: BasicMetadata
    inferred: InferredMetadata
    created_at: datetime
    updated_at: datetime


@dataclass
class ChunkRecord:
    """One permanently stored chunk, keyed by the vector id.

    ``vector_id`` is what a search returns; the rest is what a citation needs
    (the text itself plus where it came from inside the document).
    """

    vector_id: int
    job_id: str
    chunk_index: int
    text: str
    page_number: int | None = None
    section_title: str | None = None
    start_offset: int | None = None
    end_offset: int | None = None


# ── Embedding ─────────────────────────────────────────────────────────────


@dataclass
class EmbeddingResult:
    vector: list[float]
    job_id: str
    chunk_id: str


# ── Retrieval ─────────────────────────────────────────────────────────────


class SearchStrategy(str, Enum):
    DENSE = "dense"
    SPARSE = "sparse"
    HYBRID = "hybrid"


@dataclass(frozen=True)
class Query:
    text: str
    top_k: int = 10
    strategy: SearchStrategy = SearchStrategy.HYBRID

    def __post_init__(self) -> None:
        if not self.text or not self.text.strip():
            raise ValueError("Query text must not be empty.")
        if self.top_k <= 0:
            raise ValueError("top_k must be greater than zero.")


@dataclass
class RetrievalCandidate:
    """One retriever's hit, before fusion. ``rank`` is 1-based."""

    vector_id: int
    score: float
    rank: int
    source: str


@dataclass
class SearchResult:
    """A fused, text-resolved hit returned by the search service."""

    vector_id: int
    job_id: str
    chunk_index: int
    text: str
    score: float
    rank: int
    sources: list[str] = field(default_factory=list)
    start_offset: int | None = None
    end_offset: int | None = None
    page_number: int | None = None
    section_title: str | None = None
    # Set only when a reranker ran: the pre-rerank (dense+BM25+RRF) score,
    # preserved alongside `score` (which becomes the rerank score in that
    # case) so you can see what the reranker changed, not just the end
    # result -- useful for debugging/tuning the reranker itself.
    retrieval_score: float | None = None


# ── Generation ────────────────────────────────────────────────────────────
# The LLM answering layer. Content is modelled as a list of typed blocks so
# adding a modality later (images, tables) is additive: a new ContentBlock
# subclass plus adapter serialisation, with the port and orchestration
# unchanged. Only TextContent is implemented in stage 1.


class Role(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


@dataclass
class ContentBlock:
    """Base for a single piece of message content. Modality-neutral on purpose
    -- it declares nothing image- or table-specific, so a future ImageContent
    slots in without reshaping this base."""


@dataclass
class TextContent(ContentBlock):
    text: str


@dataclass
class Message:
    """One turn sent to the LLM. ``content`` is a list of blocks, not a bare
    string, so multimodal turns need no interface change later."""

    role: Role
    content: list[ContentBlock]


@dataclass(frozen=True)
class LLMCapabilities:
    """What the configured model/adapter can do. The ContextBuilder reads
    ``max_context`` to budget, and the assembler will read ``supports_images``
    once image chunks exist -- so a text-only model configured today degrades
    gracefully instead of failing on a retrieved image."""

    max_context: int
    supports_streaming: bool = True
    supports_images: bool = False
    supports_tools: bool = False


@dataclass
class Delta:
    """One streamed increment of the answer text."""

    text: str


@dataclass
class Citation:
    """A source the answer referenced, resolved back to its document location.

    ``marker`` is the in-text handle (e.g. "1" for a "[1]" reference) the model
    was asked to cite with; the rest locates it for display.
    """

    marker: str
    vector_id: int
    job_id: str
    path: str | None = None
    page_number: int | None = None
    section_title: str | None = None


@dataclass
class Answer:
    """The generated answer plus the sources it cited and run metadata."""

    text: str
    citations: list[Citation] = field(default_factory=list)
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


# ── Image analysis (scaffolding) ────────────────────────────────────────
# Contracts + dataclasses for the not-yet-wired image analysis stage: no
# concrete analyzer exists yet (see modules/image_analysis/infrastructure/),
# and discovery does not route image files here. Kept additive and inert
# until real analyzers land.


@dataclass(slots=True)
class ImageContext:
    """Where an image came from: a standalone file, or embedded in a document
    at a given page/position."""

    image_path: Path
    parent_document: Path | None = None
    page_number: int | None = None
    image_index: int | None = None
    bounding_box: tuple[int, int, int, int] | None = None


class ImageType(str, Enum):
    PHOTO = "photo"
    SCREENSHOT = "screenshot"
    DOCUMENT = "document"
    CHART = "chart"
    DIAGRAM = "diagram"
    TABLE = "table"
    LOGO = "logo"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class ImageAnalysisResult:
    """The combined output of the analysis pipeline for one image."""

    context: ImageContext
    image_type: ImageType | None = None
    caption: str | None = None
    ocr_text: str | None = None
    detected_objects: list[str] = field(default_factory=list)
    scene: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class CaptionResult:
    caption: str


@dataclass(slots=True)
class OCRResult:
    text: str


@dataclass(slots=True)
class ObjectDetectionResult:
    labels: list[str] = field(default_factory=list)


@dataclass(slots=True)
class SceneResult:
    scene: str | None = None
