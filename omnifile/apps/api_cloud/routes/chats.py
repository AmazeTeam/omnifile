"""GET/DELETE /chats -- tenant-scoped, structurally identical to
apps/api/routes/chats.py. Only the dependency differs: TenantServices (from
the authenticated session) instead of one global app.state singleton.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from omnifile.apps.api_cloud.dependencies import get_tenant_services
from omnifile.apps.api_cloud.tenant_services import TenantServices
from omnifile.apps.api_shared.wire import ChatMessageOut, ChatSummaryOut, CitationOut

router = APIRouter()


@router.get("/chats")
def list_chats(services: TenantServices = Depends(get_tenant_services)) -> list[ChatSummaryOut]:
    return [
        ChatSummaryOut(
            id=s.id,
            title=s.title,
            createdAt=s.created_at.isoformat(),
            updatedAt=s.updated_at.isoformat(),
        )
        for s in services.chat_store.list_sessions()
    ]


@router.get("/chats/{chat_id}/messages")
def get_chat_messages(
    chat_id: str, services: TenantServices = Depends(get_tenant_services)
) -> list[ChatMessageOut]:
    return [
        ChatMessageOut(
            role=m.role.value,
            text=m.text,
            citations=[
                CitationOut(
                    marker=c.marker,
                    vectorId=c.vector_id,
                    jobId=c.job_id,
                    path=c.path,
                    pageNumber=c.page_number,
                    sectionTitle=c.section_title,
                    score=c.score,
                )
                for c in m.citations
            ],
            createdAt=m.created_at.isoformat() if m.created_at else "",
        )
        for m in services.chat_store.get_messages(chat_id)
    ]


@router.delete("/chats/{chat_id}")
def delete_chat(
    chat_id: str, services: TenantServices = Depends(get_tenant_services)
) -> dict:
    deleted = services.chat_store.delete_session(chat_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Chat not found.")
    return {"deleted": True}
