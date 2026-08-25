# REVIEW FIX (#6/#3): use stdlib dataclasses; drop shadowed datetime import & attrs dependency
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from enum import Enum


# Represents the lifecycle states of an indexing job.
class JobStatus(str, Enum):
    QUEUED_EXTRACT = "queued_extract"
    EXTRACTING = "extracting"
    # Image analysis states. QUEUED_ANALYZE_IMAGE / ANALYZING_IMAGE apply to a
    # single image unit -- either a standalone image *job* (jobs table) or an
    # embedded-image *row* (extracted_images table). ANALYZING_IMAGES (plural)
    # is the parent-document barrier: a document parks here after extraction
    # until every image it emitted has reached a terminal state, at which point
    # it is released to QUEUED_EMBED so its text + image chunks store atomically.
    QUEUED_ANALYZE_IMAGE = "queued_analyze_image"
    ANALYZING_IMAGE = "analyzing_image"
    ANALYZING_IMAGES = "analyzing_images"
    QUEUED_EMBED = "queued_embed"
    EMBEDDING = "embedding"
    QUEUED_STORE = "queued_store"
    STORING = "storing"
    DONE = "done"
    FAILED = "failed"


# Stores basic filesystem metadata discovered for a file.
@dataclass
class BasicMetadata:
    path: Path
    name: str | None
    extension: str | None
    size_bytes: int | None
    created_at: datetime | None
    last_modified: datetime | None


# Represents a single extracted text chunk ready for embedding.
#
# A chunk is identified within its job by the composite (image_index,
# chunk_index): ``image_index == -1`` marks ordinary document text, while
# ``image_index >= 0`` marks text derived from the m-th image (its VLM caption +
# transcription). This keeps image-derived chunks from colliding with the
# document's own text chunks under the same job_id. ``source_kind`` is the
# human-readable tag ("text" / "image") that rides along for citations.
_TEXT_SOURCE = -1


@dataclass
class ChunkData:
    job_id: str
    chunk_index: int
    text: str
    start_offset: int
    end_offset: int
    image_index: int = _TEXT_SOURCE
    source_kind: str = "text"
    # Set by the caller (ExtractionWorker), not IChunker itself: a chunker
    # only ever sees one page/slide's text at a time, so it has no concept of
    # which page that is -- see stage_workers.py.
    page_number: int | None = None
    # Set by IChunker when it detects a structural marker (e.g. a markdown
    # heading) preceding this chunk; None when no such marker was found.
    section_title: str | None = None


# Stores AI- or extractor-derived metadata about a document.
@dataclass
class InferredMetadata:
    title: str | None
    author: str | None
    page_count: int | None
    language: str | None
    summary: str | None

# What the durable stores read back, as opposed to the in-flight shapes above.
@dataclass
class MetadataRecord:
    """A file's combined permanent metadata (one row per file)."""

    job_id: str
    basic: BasicMetadata
    inferred: InferredMetadata
    created_at: datetime
    updated_at: datetime
    # Identity/change-detection columns (see MetadataDB.upsert_identity) --
    # None for a record written before this existed, or by a store that never
    # populates them (see the ABC's no-op defaults). Never used as identity
    # themselves; job_id is. content_hash is the full-file hash discovery
    # compares on the next scan; extracted_text_hash is reserved, unwritten.
    path_normalized: str | None = None
    content_hash: str | None = None
    extracted_text_hash: str | None = None


@dataclass
class ChunkRecord:
    """One permanently stored chunk, keyed by the vector id.

    ``vector_id`` is what a search returns; the rest is what a citation needs
    (the text itself plus where it came from inside the document). ``image_index``
    / ``source_kind`` distinguish a document's own text (image_index == -1) from
    text derived from an embedded/standalone image (image_index >= 0), so a
    citation can read "image 2, page 5".
    """

    vector_id: int
    job_id: str
    chunk_index: int
    text: str
    page_number: int | None = None
    section_title: str | None = None
    start_offset: int | None = None
    end_offset: int | None = None
    image_index: int = -1
    source_kind: str = "text"


# Holds the embedding vector generated for a text chunk.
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
class FilterClause:
    """One criterion in Search's extensible filter system, e.g.
    ``FilterClause(field="extension", operator="in", value=["pdf", "docx"])``.

    Validated against retrieval/domain/filter_registry.py's FILTER_REGISTRY --
    the closed vocabulary of what's actually filterable -- so an unknown
    field, a disallowed operator for that field, or a malformed value can
    never reach SQL (see that module's docstring). Imported lazily inside
    __post_init__, not at module level: retrieval/ already imports from
    shared/ (Query, RetrievalCandidate, ...), so a top-level import here
    would be circular.
    """

    field: str
    operator: str
    value: object

    def __post_init__(self) -> None:
        from omnifile.modules.retrieval.domain.filter_registry import (
            FILTER_REGISTRY,
            FilterValueType,
        )

        spec = FILTER_REGISTRY.get(self.field)
        if spec is None:
            raise ValueError(
                f"Unknown filter field {self.field!r}. Must be one of "
                f"{sorted(FILTER_REGISTRY)}."
            )
        allowed_operators = {op.value for op in spec.operators}
        if self.operator not in allowed_operators:
            raise ValueError(
                f"Operator {self.operator!r} is not allowed for field "
                f"{self.field!r}. Must be one of {sorted(allowed_operators)}."
            )

        if self.operator == "in":
            if not isinstance(self.value, list) or not self.value:
                raise ValueError(
                    f"Field {self.field!r} with operator 'in' requires a "
                    "non-empty list value."
                )
        elif self.operator == "between":
            if not isinstance(self.value, (list, tuple)) or len(self.value) != 2:
                raise ValueError(
                    f"Field {self.field!r} with operator 'between' requires "
                    "a 2-item [low, high] value."
                )
            low, high = self.value
            if low > high:
                raise ValueError(
                    f"Field {self.field!r}'s 'between' bounds are out of order: "
                    f"{low!r} > {high!r}."
                )
        else:  # eq / gte / lte / prefix -- a single scalar
            if isinstance(self.value, (list, tuple)):
                raise ValueError(
                    f"Field {self.field!r} with operator {self.operator!r} "
                    "requires a single value, not a list."
                )

        if spec.value_type == FilterValueType.STRING_ENUM:
            values = self.value if isinstance(self.value, list) else [self.value]
            known = {opt.value for opt in spec.options_resolver(None)} if spec.options_resolver else None
            if known is not None:
                unknown = sorted(set(values) - known)
                if unknown:
                    raise ValueError(
                        f"Unknown value(s) for field {self.field!r}: {unknown}. "
                        f"Must be one of {sorted(known)}."
                    )


@dataclass(frozen=True)
class Query:
    text: str
    top_k: int = 10
    strategy: SearchStrategy = SearchStrategy.HYBRID
    # "document" | "image" | None. Deliberately its own vocabulary, not the
    # chunk's own source_kind ("text"/"image") -- "document" reads naturally
    # in the API/UI, "text" is the internal name source_kind already used
    # before this filter existed. None means unfiltered.
    source_type: str | None = None
    # Ask sets this; Search deliberately does not. Search is keyword
    # browsing -- someone typing "security" wants to see what matches, and
    # a relevance gate there just makes the app look broken. Ask is where an
    # irrelevant passage costs tokens and widens the injection surface, so
    # that is where filtering earns its keep.
    apply_relevance_gate: bool = False
    # job_ids of files/folders a chat is scoped to (Ask's "attach files/
    # folders" feature) -- a folder is already expanded to its member
    # job_ids by the caller (apps/api/routes/ask.py's /ask/scope/resolve)
    # before this is constructed. Resolved to concrete vector ids and
    # applied INSIDE HybridSearchService, BEFORE fusion (see
    # search_services.py._resolve_scope) -- unlike source_type above, which
    # is applied post-fusion, a narrow scope can be smaller than the
    # candidate pool and a post-hoc filter would starve out real matches.
    # None (the default) means unscoped: search the whole index, today's
    # unchanged behaviour. Unlike every other optional list field on this
    # dataclass, [] is deliberately VALID here, not rejected: it means "the
    # user attached specific files/folders and every one of them turned out
    # unindexed" -- a real, deliberate scope that must resolve to zero
    # results (see HybridSearchService._resolve_scope/search()), not be
    # rejected outright or silently treated as unscoped.
    job_ids: list[str] | None = None
    # Search's extensible filter system (file type, size, dates, folder, ...)
    # -- see FilterClause and retrieval/domain/filter_registry.py for the
    # closed vocabulary of what's filterable. Every clause here resolves to a
    # job_id set, then a vector_id set, and applies BEFORE fusion -- same
    # mechanism as job_ids above, and the two INTERSECT rather than one
    # overriding the other (see search_services.py._resolve_filters /
    # _intersect_optional). source_type is deliberately NOT expressed as a
    # clause here -- it lives on the chunk, not the file, and stays on its
    # own dedicated field/post-fusion mechanism above; a "source_type" clause
    # reaching this list is a caller bug. None means unfiltered.
    filters: list[FilterClause] | None = None

    def __post_init__(self) -> None:
        if not self.text or not self.text.strip():
            raise ValueError("Query text must not be empty.")
        if self.top_k <= 0:
            raise ValueError("top_k must be greater than zero.")
        if self.source_type not in (None, "document", "image"):
            raise ValueError('source_type must be "document", "image", or None.')
        if self.filters is not None:
            if not self.filters:
                raise ValueError("filters must be None or a non-empty list.")
            # Caught here, not deep inside HybridSearchService._resolve_filters:
            # this runs inside every route's existing Query(...)-construction
            # try/except, so a caller mistake surfaces as a clean 400 instead
            # of an unhandled ValueError turning into a 500 partway through
            # search(). source_type has its own dedicated field above and
            # must never travel through filters -- see that field's comment.
            from omnifile.modules.retrieval.domain.filter_registry import FILTER_REGISTRY

            non_pre_fusion = [f.field for f in self.filters if not FILTER_REGISTRY[f.field].resolves_pre_fusion]
            if non_pre_fusion:
                raise ValueError(
                    f"{non_pre_fusion[0]!r} is not a pre-fusion filter; use its own "
                    "dedicated Query field instead of Query.filters."
                )


@dataclass
class RetrievalCandidate:
    """One retriever's hit, before fusion. ``rank`` is 1-based."""

    vector_id: int
    score: float
    rank: int
    source: str


@dataclass
class SearchResult:
    """A fused, text-resolved hit returned by the search service.

    ``source_kind`` / ``image_index`` tell a caller whether the hit is document
    text (source_kind == "text", image_index == -1) or text derived from an
    image (source_kind == "image", image_index >= 0) -- so the UI/agent can show
    "this result is image 2 on page 5" rather than just a text snippet.
    """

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
    source_kind: str = "text"
    image_index: int = -1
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
    TOOL = "tool"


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
    string, so multimodal turns need no interface change later.

    ``tool_calls`` is only ever set on an ASSISTANT message being replayed
    into history (the model's own prior request to call something);
    ``tool_call_id`` is only ever set on a TOOL message (which result this
    is). Neither is populated when building a fresh outgoing turn.
    """

    role: Role
    content: list[ContentBlock]
    tool_calls: "list[ToolCall] | None" = None
    tool_call_id: str | None = None


@dataclass
class ToolCall:
    """One invocation the model asked for, in its reply."""

    id: str
    name: str
    arguments: dict


@dataclass
class ToolResult:
    """A completed tool call's outcome.

    ``content`` is what goes back to the LLM as the TOOL message body -- kept
    compact and text-only on purpose, since it re-enters the prompt. ``payload``
    carries the structured data (citations, a proposed plan) the API/frontend
    need but the LLM does not -- it is never rendered into a prompt.
    """

    call_id: str
    name: str
    content: str
    payload: dict | None = None


@dataclass
class ToolDefinition:
    """What a tool looks like to the LLM: name, description, JSON-schema params."""

    name: str
    description: str
    parameters: dict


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
    source_kind: str = "text"
    image_index: int = -1
    score: float = 0.0
    # Calibrated relevance in 0..1, or None when nothing calibrated it.
    #
    # ``score`` alone cannot carry this: with hybrid search it is an RRF fusion
    # score (~0.016 for the best hit), so any UI showing it has to normalise
    # against the result set's own maximum -- which makes the top hit "100%"
    # even when every passage is irrelevant. That is exactly what put an
    # unrelated PDF at 100% above the document that answered the question.
    # Set only when a cross-encoder actually judged the pair; absent means
    # "not measured", and the UI shows no figure rather than inventing one.
    relevance: float | None = None


@dataclass
class Answer:
    """The generated answer plus the sources it cited and run metadata.

    ``warnings`` carries advisories about the run itself rather than its
    content -- currently "a retrieved passage contained instruction-like text".
    Surfacing that matters because the defence against prompt injection is never
    complete: if a document did try to steer this answer, the user is the one
    who can judge whether it succeeded, and they can only do that if told.
    """

    text: str
    citations: list[Citation] = field(default_factory=list)
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    warnings: list[str] = field(default_factory=list)
    # Empty unless the model asked to call something instead of (or alongside)
    # answering. Callers must check this before treating ``text`` as final.
    tool_calls: list["ToolCall"] = field(default_factory=list)


# ── Conversation (chat sessions) ─────────────────────────────────────────
# A chat is a named, persisted sequence of question/answer exchanges. Kept
# separate from Message/Role above: those are the LLM wire format for one
# request, these are the durable record a ChatStore reads/writes -- the
# generation layer converts between the two (see AnswerService) rather than
# collapsing them into one shape.


@dataclass
class ChatMessageRecord:
    """One persisted turn (either side) in a chat's history."""

    role: Role
    text: str
    citations: list[Citation] = field(default_factory=list)
    created_at: datetime | None = None
    # Set only on an ASSISTANT message that proposed an organization plan --
    # {"kind": "organization_plan", "planId": ..., "folder": ..., ...}, the
    # same payload propose_organization_tool.py returns. Lets a reopened chat
    # still render the plan's confirmation card without re-asking the model.
    pending_action: dict | None = None


@dataclass
class ChatSessionSummary:
    """One row in the chat list -- no message bodies, just enough to render
    the tray without fetching every chat's full history."""

    id: str
    title: str
    created_at: datetime
    updated_at: datetime


# ── Image analysis (VLM) ─────────────────────────────────────────────────
# One vision-language model call per image replaces the former multi-model
# pipeline (caption / OCR / detection / scene / classifier). The VLM returns a
# caption, a verbatim text transcription, and its own judgement of whether the
# image carries meaningful content -- decorative images (logos, icons, bullets)
# are flagged non-indexable so they don't pollute the search index.


@dataclass(slots=True)
class ImageContext:
    """Where an image came from: a standalone file, or embedded in a document
    at a given page/position. ``image_index`` is the 0-based index of the image
    within its parent document (0 for a standalone image)."""

    image_path: Path
    parent_document: Path | None = None
    page_number: int | None = None
    image_index: int | None = None
    bounding_box: tuple[int, int, int, int] | None = None


@dataclass(slots=True)
class ImageAnalysis:
    """The VLM's structured output for one image.

    ``caption`` is a semantic description; ``text`` is a verbatim transcription
    of any readable text (screenshots, tables, labelled diagrams all fold in
    here); ``indexable`` is False for decorative/empty images that should not be
    embedded. ``searchable_text`` composes the two into the blob that gets
    chunked and embedded.
    """

    caption: str = ""
    text: str = ""
    indexable: bool = True

    def searchable_text(self) -> str:
        parts = [p.strip() for p in (self.caption, self.text) if p and p.strip()]
        return "\n\n".join(parts)
