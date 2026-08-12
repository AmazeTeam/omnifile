"""POST /ask -- tenant-scoped, structurally identical to
apps/api/routes/ask.py's desktop SSE endpoint. Only the dependency differs:
TenantServices (from the authenticated session) instead of one global
app.state singleton. AskRequest and the SSE frame helper are shared from
apps/api_shared/wire.py, not duplicated.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends
from starlette.concurrency import iterate_in_threadpool
from starlette.responses import StreamingResponse

from omnifile.apps.api_cloud.dependencies import get_tenant_services
from omnifile.apps.api_shared.errors import client_safe_message
from omnifile.apps.api_shared.wire import AskRequest, sse_frame

if TYPE_CHECKING:
    from omnifile.apps.api_cloud.tenant_services import TenantServices

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/ask")
async def ask(
    payload: AskRequest,
    services: "TenantServices" = Depends(get_tenant_services),
) -> StreamingResponse:
    async def event_stream():
        # Retrieval + prompt assembly happen synchronously inside .stream()
        # (AnswerService._prepare, modules/generation -- not touched here)
        # before it returns; by the time this log line fires, that stage is
        # already done using the same tenant search_service /search uses.
        logger.info("Ask: retrieval+prompt assembly starting (q=%r).", payload.question)
        streamed = services.answer_service.stream(
            payload.question, top_k=payload.topK, chat_id=payload.chatId
        )
        logger.info("Ask: LLM stream request starting.")
        delta_count = 0
        try:
            async for delta in iterate_in_threadpool(iter(streamed)):
                delta_count += 1
                yield sse_frame("delta", {"text": delta.text})
        except Exception as exc:
            logger.exception("Ask stream failed for question: %r", payload.question)
            # The real backend error, not a hardcoded generic string. The
            # LLM-client half of that reasoning holds (openai's
            # AuthenticationError says "Invalid API Key", never the key), but
            # "retrieval errors" was the gap: a psycopg failure names the host,
            # port and database user of a TENANT's database. client_safe_message
            # forwards provider errors and replaces infrastructure ones.
            yield sse_frame(
                "error",
                {"message": f"Couldn't generate a response: {client_safe_message(exc)}"},
            )
            return

        logger.info("Ask: LLM response received (%d delta chunk(s)).", delta_count)
        answer = streamed.answer
        assert answer is not None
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
        logger.info("Ask: done SSE event emitted (%d citation(s)).", len(answer.citations))

    return StreamingResponse(event_stream(), media_type="text/event-stream")
