"""
Shared API wire-contracts: desktop (apps/api) and cloud (apps/api_cloud)
both expose /search and /ask with byte-identical response shapes, because
both sit on top of the same shared-core dataclasses (modules/shared/schemas.py's
SearchResult/Answer). Before this module existed, each app defined its own
copy of these Pydantic models -- this is the single source of truth both
import from instead.

Boundary, deliberately narrow:
    - This is NOT business logic and NOT a home for anything platform-
      specific. It only exists because two apps happen to need the identical
      wire shape for the identical underlying data.
    - Neither app imports from the other (apps/api_cloud never imports
      apps/api and vice versa -- a hard rule, see both apps' HANDOFF docs).
      They both import from this third, neutral package instead.
    - Where the two apps' needs genuinely differ (e.g. IndexStatusOut --
      desktop's has per-file failedFiles, cloud's has filesDownloaded from
      Drive), each app keeps its own model. Don't force artificial parity
      here; only what's actually identical belongs in this file.
    - No new dependency: fastapi/pydantic are already base dependencies
      (apps/api needs them without the `cloud` extra installed).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Optional

from pydantic import BaseModel, Field

from omnifile.config.api import (
    MAX_CONTEXT_TOKENS,
    MAX_OUTPUT_TOKENS,
    MAX_QUESTION_CHARS,
    MAX_TEMPERATURE,
    MAX_TOP_K,
    MIN_CONTEXT_TOKENS,
)

if TYPE_CHECKING:
    from omnifile.modules.agentic.domain.entities import SchemeFolder


class LicenseStatusOut(BaseModel):
    """Omni balance snapshot -- identical shape for desktop and cloud since
    both read it off the same LicenseStore port (modules/licensing), just
    pointed at a different database. See docs/task - omni accounting.md §9."""

    omniLimit: int
    omnisConsumed: int
    omnisRemaining: int


class OmniFileUsageOut(BaseModel):
    """One file's Omni cost -- a row in LicenseUsageOut.files."""

    jobId: str
    path: str
    chunkCount: int
    imageCount: int
    omnisCharged: int


class OmniUsageOut(BaseModel):
    """Folder/file Omni breakdown for GET /license/usage. textOmnis +
    imageOmnis == totalOmnis; files is sorted by omnisCharged descending so
    "which files consumed the most" (task §7) is just the first N rows."""

    totalOmnis: int
    textOmnis: int
    imageOmnis: int
    files: list[OmniFileUsageOut]


class SearchResultOut(BaseModel):
    """Mirrors modules/shared/schemas.py's SearchResult, camelCased for the
    frontend, with metadata (path/modifiedAt/indexedAt) joined in server-side
    by each app's own /search route -- the join itself isn't shared (desktop
    and cloud each resolve it against their own MetadataDB), only this
    output shape is."""

    vectorId: int
    jobId: str
    chunkIndex: int
    text: str
    score: float
    # Calibrated 0..1 relevance, or None when no reranker judged it. `score`
    # itself is not displayable -- see modules/retrieval/domain/relevance.py.
    relevance: float | None = None
    rank: int
    sources: list[str]
    pageNumber: Optional[int] = None
    sectionTitle: Optional[str] = None
    path: str
    modifiedAt: Optional[str] = None
    indexedAt: Optional[str] = None
    # "text" | "image" -- whether this chunk is the document's own text or
    # text derived from an image (VLM caption/OCR). imageIndex is -1 for
    # document text, >= 0 for image-derived chunks. Powers the Search
    # screen's All/Documents/Images filter.
    sourceKind: str = "text"
    imageIndex: int = -1


class FilterOptionOut(BaseModel):
    """One legal value for a string_enum filter field, e.g. {"value": "pdf",
    "label": "PDF"} -- self-describing, mirrors ollama.py's
    ModelRecommendationOut convention of a value plus display context rather
    than a bare string."""

    value: str
    label: str


class FilterFieldOut(BaseModel):
    """One entry in GET /search/filters' response -- describes a single
    filterable field closely enough that a frontend control (or, eventually,
    an LLM tool) can be built from this alone, without hardcoded knowledge of
    what fields exist. Mirrors modules/retrieval/domain/filter_registry.py's
    FilterFieldSpec; this is that registry's wire projection."""

    field: str
    label: str
    description: str
    valueType: str
    operators: list[str]
    options: Optional[list[FilterOptionOut]] = None


class FiltersOut(BaseModel):
    filters: list[FilterFieldOut]


class AskRequest(BaseModel):
    """Bounded at the edge: pydantic rejects an oversized request with 422
    before retrieval runs or any token is spent. The question matters most --
    it is interpolated into the prompt verbatim and, unlike retrieved
    passages, never passed through the context budget."""

    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    topK: int = Field(default=5, ge=1, le=MAX_TOP_K)
    # Client-generated (crypto.randomUUID()) -- the frontend mints one for a
    # brand-new chat and reuses it for every later message in that chat, no
    # server round-trip needed before the first question. AnswerService uses
    # it to fold prior turns from the same chat into the prompt and to
    # persist this exchange once it completes.
    chatId: str
    # job_ids of files/folders the user attached to this chat (folders
    # already expanded client-side via /ask/scope/resolve). None/empty ->
    # unscoped, searches the whole index -- unchanged existing behaviour.
    scopeJobIds: Optional[list[str]] = None


class CitationOut(BaseModel):
    marker: str
    vectorId: int
    jobId: str
    path: Optional[str] = None
    pageNumber: Optional[int] = None
    sectionTitle: Optional[str] = None
    score: float = 0.0


class ChatSummaryOut(BaseModel):
    """One row in the chat tray -- GET /chats."""

    id: str
    title: str
    createdAt: str
    updatedAt: str


class ChatMessageOut(BaseModel):
    """One persisted turn -- GET /chats/{id}/messages."""

    role: str
    text: str
    citations: list[CitationOut] = []
    createdAt: str


Provider = Literal["groq", "ollama"]


class SettingsOut(BaseModel):
    """GenerationConfig + RetrievalConfig.default_top_k, camelCased --
    identical shape whether the underlying config is desktop's one
    process-wide app.state or cloud's one-per-tenant TenantServices; each
    app's own route resolves which scope 'current' means before building
    this. See docs/SETTINGS_ARCHITECTURE.md."""

    provider: Provider
    model: str
    baseUrl: str
    temperature: float
    maxTokens: int
    contextTokens: int
    defaultTopK: int
    apiKeyPresent: bool
    # Whether prompt-injection defences are active. Always true in a normal
    # build. ``injectionDemoAvailable`` tells the UI whether to render the
    # toggle at all -- the frontend has its own build-time flag, but the server
    # is the authority on whether flipping it would do anything.
    promptHardening: bool = True
    injectionDemoAvailable: bool = False

    # VLM (image analysis). Symmetric with the LLM fields above -- same
    # Provider type, same shape -- which is why these live here rather than
    # desktop-only, unlike embedding (see EmbeddingSettingsOut in
    # apps/api/routes/settings.py): a live VLM change cannot rebuild the
    # already-running indexing engine (see apps/api/main.py), so the UI must
    # say so; that's UI copy, not a wire-shape difference.
    vlmProvider: Provider = "groq"
    vlmModel: str | None = None
    vlmBaseUrl: str | None = None
    vlmApiKeyPresent: bool = False


class SettingsIn(BaseModel):
    # Bounded because these are a runtime cost dial: maxTokens=1_000_000 was
    # accepted before this, making every later answer as expensive as a
    # thousand normal ones.
    provider: Provider | None = None
    model: str | None = Field(default=None, max_length=200)
    baseUrl: str | None = Field(default=None, max_length=2_000)
    temperature: float | None = Field(default=None, ge=0.0, le=MAX_TEMPERATURE)
    maxTokens: int | None = Field(default=None, ge=1, le=MAX_OUTPUT_TOKENS)
    contextTokens: int | None = Field(
        default=None, ge=MIN_CONTEXT_TOKENS, le=MAX_CONTEXT_TOKENS
    )
    defaultTopK: int | None = Field(default=None, ge=1, le=MAX_TOP_K)
    # Test-mode only. Ignored entirely unless the backend was started with
    # OMNIFILE_ENABLE_INJECTION_DEMO=1 -- a normal build silently keeps
    # hardening on rather than trusting a client-supplied flag.
    promptHardening: bool | None = None

    vlmProvider: Provider | None = None
    vlmModel: str | None = None
    vlmBaseUrl: str | None = None


class TestConnectionResult(BaseModel):
    success: bool
    latencyMs: Optional[int] = None
    message: str


class OrganizeFileOut(BaseModel):
    path: str
    name: str


class OrganizeFolderOut(BaseModel):
    """One node of the proposed taxonomy.

    ``name`` is the node's own label ("Computer Vision"); ``path`` is its full
    relative location ("AI/Computer Vision"). Both are sent because the tree UI
    needs the short one to render a row and the long one as a stable key --
    deriving either from the other in the client would put the taxonomy's
    separator convention in two places.
    """

    name: str
    path: str = ""
    rationale: str
    confidence: str = "high"
    files: list[OrganizeFileOut]
    children: list["OrganizeFolderOut"] = []
    # Files here plus everything below, so a collapsed parent can show a
    # meaningful count without the client walking the subtree.
    totalFiles: int = 0


class OrganizeResponse(BaseModel):
    """The read-only clustering view's whole response -- desktop and cloud's
    /organize routes both build this from a modules/agentic Plan.scheme (the
    LangGraph organization agent's plan() output), the only difference being
    which folder that Plan was computed over. See routes/organize.py in each
    app for how that folder is resolved (a request-supplied path for desktop,
    the tenant's own last-indexed Drive download for cloud)."""

    folders: list[OrganizeFolderOut]
    warnings: list[str]

    @classmethod
    def from_scheme(
        cls, scheme: list["SchemeFolder"], warnings: list[str]
    ) -> "OrganizeResponse":
        """Expand the flat scheme into the nested tree the UI renders.

        The scheme stays flat (one entry per full path) because that is what
        plan_moves validates one destination at a time against; the tree is a
        view built here, at the wire boundary, so there is never a second
        in-memory structure that could disagree with the moves.
        """
        from omnifile.modules.agentic.domain.taxonomy import build_tree

        def to_out(node) -> OrganizeFolderOut:
            return OrganizeFolderOut(
                name=node.name,
                path=node.path,
                rationale=node.rationale,
                confidence=node.confidence,
                files=[
                    OrganizeFileOut(path=str(p), name=Path(p).name)
                    for p in node.file_paths
                ],
                children=[to_out(child) for child in node.children],
                totalFiles=node.total_files,
            )

        return cls(
            folders=[to_out(node) for node in build_tree(scheme)],
            warnings=warnings,
        )


def sse_frame(event: str, data: dict) -> str:
    """One Server-Sent Events frame. Both apps' /ask routes stream identical
    event types (delta/done/error) over this exact wire format."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def parse_filter_clauses(raw: str) -> list[FilterClause]:
    """GET /search's ``filters`` query param (a JSON-encoded array of
    ``{"field", "operator", "value"}`` objects) -> validated FilterClauses,
    with the same wire-value coercion both apps' /search routes need
    identically: DATETIME fields arrive as ISO-8601 strings (JSON has no
    date type) and are parsed to real datetime objects here -- passing a
    bare string through to psycopg would compare a ``timestamptz`` column
    against untyped text, which Postgres rejects; PATH_PREFIX (``folder``)
    values are normalized the same way ``normalize_folder_prefix`` already
    normalizes a folder path for ``count_by_path_prefixes``/removal, so a
    filter clause matches the same rows those features do.

    Raises ValueError/KeyError/TypeError on any malformed shape -- callers
    already catch these the same way they catch FilterClause's own
    validation errors (see modules/shared/schemas.py), so a route doesn't
    need two different except blocks for "bad JSON" vs "bad clause"."""
    from omnifile.modules.discoverer.domain.hashing import normalize_folder_prefix
    from omnifile.modules.retrieval.domain.filter_registry import (
        FILTER_REGISTRY,
        FilterValueType,
    )
    from omnifile.modules.shared.schemas import FilterClause

    raw_clauses = json.loads(raw)
    clauses = []
    for c in raw_clauses:
        field, operator, value = c["field"], c["operator"], c["value"]
        spec = FILTER_REGISTRY.get(field)
        if spec is not None:
            if spec.value_type == FilterValueType.DATETIME:
                if operator == "between":
                    value = [_parse_iso_datetime(v) for v in value]
                else:
                    value = _parse_iso_datetime(value)
            elif spec.value_type == FilterValueType.PATH_PREFIX:
                value = normalize_folder_prefix(value)
        clauses.append(FilterClause(field=field, operator=operator, value=value))
    return clauses


def _parse_iso_datetime(value: str):
    from datetime import datetime

    return datetime.fromisoformat(value)
