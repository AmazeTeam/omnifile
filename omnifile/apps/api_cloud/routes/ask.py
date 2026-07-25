"""POST /ask -- tenant-scoped, structurally identical to
apps/api/routes/ask.py's desktop SSE endpoint. Only the dependency differs:
TenantServices (from the authenticated session) instead of one global
app.state singleton.
"""
from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from starlette.concurrency import iterate_in_threadpool
from starlette.responses import StreamingResponse

from omnifile.apps.api_cloud.dependencies import get_tenant_services

if TYPE_CHECKING:
    from omnifile.apps.api_cloud.tenant_services import TenantServices

logger = logging.getLogger(__name__)

router = APIRouter()


class AskRequest(BaseModel):
    question: str
    topK: int = 5


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/ask")
async def ask(
    payload: AskRequest,
    services: "TenantServices" = Depends(get_tenant_services),
) -> StreamingResponse:
    async def event_stream():
        streamed = services.answer_service.stream(payload.question, top_k=payload.topK)
        try:
            async for delta in iterate_in_threadpool(iter(streamed)):
                yield _sse("delta", {"text": delta.text})
        except Exception:
            logger.exception("Ask stream failed for question: %r", payload.question)
            yield _sse("error", {"message": "Couldn't generate a response. Try again."})
            return

        answer = streamed.answer
        assert answer is not None
        yield _sse(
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
                    }
                    for c in answer.citations
                ],
                "finishReason": answer.finish_reason,
                "promptTokens": answer.prompt_tokens,
                "completionTokens": answer.completion_tokens,
            },
        )

    return StreamingResponse(event_stream(), media_type="text/event-stream")
