"""POST /ask -- streams an answer as Server-Sent Events.

Bridges AnswerService.stream()'s synchronous generator (the openai SDK's
blocking HTTP client underneath) onto FastAPI's async response via
Starlette's iterate_in_threadpool, so each blocking `next()` call runs off
the event loop instead of stalling it.

Wire contract (SSE frames):
  event: delta  data: {"text": "..."}                          -- repeated
  event: done   data: {"text", "citations", "finishReason", ...} -- once
  event: error  data: {"message": "..."}                        -- instead of done, on failure

If the client disconnects (Stop/Esc aborts the fetch), Starlette cancels
this generator: no further deltas are requested and no `done`/`error` frame
is ever sent. Whether the single in-flight blocking read to the LLM
provider is itself interrupted (vs. quietly discarded once it returns) is
not something this layer can guarantee -- see the frozen spec's note on
unproven cancellation semantics.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends
from starlette.concurrency import iterate_in_threadpool
from starlette.responses import StreamingResponse

from omnifile.apps.api.dependencies import get_answer_service
from omnifile.apps.api_shared.concurrency import ASK_LIMITER
from omnifile.apps.api_shared.errors import client_safe_message
from omnifile.apps.api_shared.wire import AskRequest, sse_frame

if TYPE_CHECKING:
    from omnifile.modules.generation.application.answer_service import AnswerService

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/ask")
async def ask(
    payload: AskRequest,
    answer_service: "AnswerService" = Depends(get_answer_service),
) -> StreamingResponse:
    # Taken before the response object exists and released only when the
    # generator below finishes, fails, or the client disconnects. Releasing
    # on StreamingResponse construction would cap nothing: the object is
    # built in microseconds while the generation it represents runs for
    # seconds, so every request would appear to have finished instantly.
    ASK_LIMITER.acquire()

    async def event_stream():
        streamed = answer_service.stream(
            payload.question, top_k=payload.topK, chat_id=payload.chatId
        )
        try:
            async for delta in iterate_in_threadpool(iter(streamed)):
                yield sse_frame("delta", {"text": delta.text})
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
                "finishReason": answer.finish_reason,
                "promptTokens": answer.prompt_tokens,
                "completionTokens": answer.completion_tokens,
                "warnings": answer.warnings,
            },
        )

    return StreamingResponse(
        ASK_LIMITER.hold_until_stream_ends(event_stream()),
        media_type="text/event-stream",
    )
