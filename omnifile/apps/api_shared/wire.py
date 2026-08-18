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

from pydantic import BaseModel

if TYPE_CHECKING:
    from omnifile.modules.agentic.domain.entities import SchemeFolder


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


class AskRequest(BaseModel):
    question: str
    topK: int = 5
    # Client-generated (crypto.randomUUID()) -- the frontend mints one for a
    # brand-new chat and reuses it for every later message in that chat, no
    # server round-trip needed before the first question. AnswerService uses
    # it to fold prior turns from the same chat into the prompt and to
    # persist this exchange once it completes.
    chatId: str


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
    provider: Provider | None = None
    model: str | None = None
    baseUrl: str | None = None
    temperature: float | None = None
    maxTokens: int | None = None
    contextTokens: int | None = None
    defaultTopK: int | None = None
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
