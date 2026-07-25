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
from typing import Optional

from pydantic import BaseModel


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


class AskRequest(BaseModel):
    question: str
    topK: int = 5


def sse_frame(event: str, data: dict) -> str:
    """One Server-Sent Events frame. Both apps' /ask routes stream identical
    event types (delta/done/error) over this exact wire format."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"
