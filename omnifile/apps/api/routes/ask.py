"""POST /ask -- streams an answer as Server-Sent Events.

Bridges IChatAgent.stream()'s synchronous generator (the openai SDK's
blocking HTTP client underneath) onto FastAPI's async response via
Starlette's iterate_in_threadpool, so each blocking `next()` call runs off
the event loop instead of stalling it.

Talks to the tool-calling chat agent now, not AnswerService directly: search
runs only when the model decides a question needs it (see
docs/agentic/chat_agent_plan.md) -- "hello" no longer touches the retrieval
pipeline at all. ``tool_call``/``tool_result`` frames are genuinely live --
emitted as the agent<->tools loop actually runs, not synthesized afterward --
so a client can show "Searching your documents..." before an answer exists,
the way Claude Code shows a tool invocation before its result. Only the
"delta" frames chunk an already-finished answer rather than streaming live
provider tokens -- see StreamedChatAnswer's docstring for why.

Wire contract (SSE frames):
  event: tool_call    data: {"callId", "name", "arguments"}                     -- zero or more, before the model has an answer
  event: tool_result  data: {"callId", "name", "summary"}                       -- one per tool_call, after it resolves
  event: delta         data: {"text": "..."}                                    -- repeated
  event: done           data: {"text", "citations", "warnings", "pendingAction"} -- once
  event: error          data: {"message": "..."}                                -- instead of done, on failure
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from starlette.concurrency import iterate_in_threadpool
from starlette.responses import StreamingResponse

from omnifile.apps.api.dependencies import get_chat_agent, get_metadata_db
from omnifile.apps.api_shared.concurrency import ASK_LIMITER
from omnifile.apps.api_shared.errors import client_safe_message
from omnifile.apps.api_shared.wire import AskRequest, sse_frame
from omnifile.modules.discoverer.domain.hashing import normalize_path

if TYPE_CHECKING:
    from omnifile.modules.agentic.contracts.chat_agent import IChatAgent
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB

logger = logging.getLogger(__name__)

router = APIRouter()


class ScopeResolveRequest(BaseModel):
    # Raw filesystem paths from the OS file/folder picker or a drag-and-drop
    # -- either files or folders, mixed, in any order. Desktop-only: there is
    # no local filesystem to browse on the cloud backend.
    paths: list[str]


class ScopeItemOut(BaseModel):
    path: str
    name: str
    isFolder: bool
    jobIds: list[str]
    docCount: int


class ScopeResolveResponse(BaseModel):
    items: list[ScopeItemOut]
    # Union of every item's jobIds, de-duplicated -- what the caller actually
    # sends back as AskRequest.scopeJobIds.
    jobIds: list[str]


@router.post("/ask")
async def ask(
    payload: AskRequest,
    chat_agent: "IChatAgent" = Depends(get_chat_agent),
) -> StreamingResponse:
    # Taken before the response object exists and released only when the
    # generator below finishes, fails, or the client disconnects. Releasing
    # on StreamingResponse construction would cap nothing: the object is
    # built in microseconds while the generation it represents runs for
    # seconds, so every request would appear to have finished instantly.
    ASK_LIMITER.acquire()

    async def event_stream():
        streamed = chat_agent.stream(
            payload.question,
            top_k=payload.topK,
            chat_id=payload.chatId,
            scope_job_ids=payload.scopeJobIds,
        )
        try:
            async for event in iterate_in_threadpool(iter(streamed)):
                if event.kind == "tool_call":
                    yield sse_frame("tool_call", {
                        "callId": event.tool_call_id, "name": event.tool_name,
                        "arguments": event.tool_arguments,
                    })
                elif event.kind == "tool_result":
                    yield sse_frame("tool_result", {
                        "callId": event.tool_call_id, "name": event.tool_name,
                        "summary": event.tool_summary,
                    })
                else:
                    yield sse_frame("delta", {"text": event.text})
        except Exception as exc:
            logger.exception("Ask stream failed for question: %r", payload.question)
            # Real backend error, not a hardcoded generic string -- a generic
            # one sends users log-hunting for something the response already
            # knew. But this except also catches PostgreSQL failures, whose
            # text names the host, port and database user, so the message goes
            # through client_safe_message: provider errors forwarded (they
            # carry no credentials), infrastructure errors reduced to a generic
            # sentence. The full traceback is in the log line above either way.
            yield sse_frame(
                "error",
                {"message": f"Couldn't generate a response: {client_safe_message(exc)}"},
            )
            return

        answer = streamed.answer
        assert answer is not None  # the iterator above always sets it before exhausting
        yield sse_frame(
            "done",
            {
                "text": answer.text,
                "citations": [
                    {
                        "marker": c.marker,
                        "vectorId": c.vector_id,
                        "jobId": c.job_id,
                        "path": c.path,
                        "pageNumber": c.page_number,
                        "sectionTitle": c.section_title,
                        "score": c.score,
                        "relevance": c.relevance,
                    }
                    for c in answer.citations
                ],
                "warnings": answer.warnings,
                # Set only when this turn called propose_organization -- see
                # propose_organization_tool.py for the payload shape. The
                # frontend renders it as a clickable plan card (same data
                # ApplyOrganizationDialog already consumes from /organize);
                # applying it is POST /organize/apply {planId}, outside this
                # stream entirely -- see docs/agentic/chat_agent_plan.md §5.
                "pendingAction": answer.pending_action,
            },
        )

    return StreamingResponse(
        ASK_LIMITER.hold_until_stream_ends(event_stream()),
        media_type="text/event-stream",
    )


@router.post("/ask/scope/resolve")
def resolve_scope(
    payload: ScopeResolveRequest,
    metadata_db: "MetadataDB" = Depends(get_metadata_db),
) -> ScopeResolveResponse:
    """Turn raw filesystem paths (a drag-drop or a file/folder picker
    selection) into the job_ids AskRequest.scopeJobIds expects.

    No dedicated file-vs-folder flag from the client: this reuses the exact
    identity lookups discovery/Library already rely on (MetadataDB.get_by_path,
    list_job_ids_by_path_prefix) rather than adding a second file-tracking
    concept. A path that matches a single indexed file's own path is a file;
    otherwise it's treated as a folder prefix, indexed or not -- a folder with
    zero indexed documents under it just resolves to an empty jobIds list,
    which the caller surfaces rather than silently dropping the attachment.

    A path that ISN'T indexed still needs an accurate isFolder -- the desktop
    app offers an "Index this file"/"Index this folder" action off this
    response, and those need different copy and different POST /index
    semantics (one file vs. a recursive folder walk). Real filesystem access
    is safe here (unlike the rest of this file, which never touches the
    caller's disk): this route only exists on the desktop backend, which is
    the same machine the path is on -- see ScopeResolveRequest's docstring.
    A path that no longer exists on disk at all (deleted, unmounted network
    drive) falls back to the folder-prefix branch, same as before this
    fix -- there is no fourth "missing" state in the wire response, and that
    branch is a safe no-op (resolves to zero job_ids) either way.

    Resolved (`Path.resolve()`) before either lookup, matching
    `File_Discoverer.discover_path`'s own `Path(path).resolve()` -- every
    path stored in `metadata` is the CANONICAL form (true on-disk case,
    `.`/`..` collapsed, symlinks/junctions/reparse points followed), never
    whatever raw string the client happened to send. Skipping this here was
    a real bug, found live: a file/folder indexed successfully but reached
    through a path `.resolve()` would change (a case difference, a OneDrive
    reparse point, a mapped drive) could never resolve as indexed
    afterwards -- polling `/ask/scope/resolve` again and again returned the
    same empty result forever, since the two sides were comparing different
    strings for the same file, not racing. Only re-picking the SAME target
    through a picker that happened to return an already-canonical path (or
    editing it) masked this as "removing and reselecting fixes it."
    """
    items: list[ScopeItemOut] = []
    seen_job_ids: dict[str, None] = {}
    for raw_path in payload.paths:
        resolved_path = str(Path(raw_path).resolve())
        name = Path(raw_path).name or raw_path
        # Exact-file match compares path_normalized (see MetadataDB.get_by_path).
        # The prefix search below intentionally does NOT normalize case -- it
        # matches on the raw stored `path` column, same as remove_folder's
        # list_job_ids_by_path_prefix(path) call in indexing.py -- but DOES
        # need the same .resolve() discovery already applied, or the compare
        # is apples to oranges regardless of case.
        record = metadata_db.get_by_path(normalize_path(resolved_path))
        if record is not None:
            job_ids = [record.job_id]
            is_folder = False
        elif Path(resolved_path).is_file():
            # Not indexed, but a real file on disk -- previously misreported
            # as isFolder=True (found live), since this branch only ever
            # checked the database, never the filesystem.
            job_ids = []
            is_folder = False
        else:
            job_ids = metadata_db.list_job_ids_by_path_prefix(resolved_path)
            is_folder = True
        for job_id in job_ids:
            seen_job_ids[job_id] = None
        items.append(
            ScopeItemOut(
                path=raw_path,
                name=name,
                isFolder=is_folder,
                jobIds=job_ids,
                docCount=len(job_ids),
            )
        )
    return ScopeResolveResponse(items=items, jobIds=list(seen_job_ids))
