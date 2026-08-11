"""GET/DELETE /chats -- the tray's read/delete surface. Creating a chat and
appending messages both happen implicitly inside POST /ask (see ask.py);
there is no POST /chats, because a chat is just whatever chat_id the first
/ask call for it used.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException

from omnifile.apps.api.dependencies import get_chat_store
from omnifile.apps.api_shared.wire import ChatMessageOut, ChatSummaryOut, CitationOut

if TYPE_CHECKING:
    from omnifile.modules.conversation.contracts.chat_store import ChatStore

router = APIRouter()


@router.get("/chats")
def list_chats(chat_store: "ChatStore" = Depends(get_chat_store)) -> list[ChatSummaryOut]:
    return [
        ChatSummaryOut(
            id=s.id,
            title=s.title,
            createdAt=s.created_at.isoformat(),
            updatedAt=s.updated_at.isoformat(),
        )
        for s in chat_store.list_sessions()
    ]


@router.get("/chats/{chat_id}/messages")
def get_chat_messages(
    chat_id: str, chat_store: "ChatStore" = Depends(get_chat_store)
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
        for m in chat_store.get_messages(chat_id)
    ]


@router.delete("/chats/{chat_id}")
def delete_chat(chat_id: str, chat_store: "ChatStore" = Depends(get_chat_store)) -> dict:
    deleted = chat_store.delete_session(chat_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Chat not found.")
    return {"deleted": True}
