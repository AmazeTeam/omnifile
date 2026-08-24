from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import datetime, timezone

from omnifile.modules.conversation.contracts.chat_store import ChatStore
from omnifile.modules.conversation.domain.titles import derive_title
from omnifile.modules.shared.db_pool import get_pool
from omnifile.modules.shared.postgres_init import CHAT_MESSAGES_TABLE, CHAT_SESSIONS_TABLE
from omnifile.modules.shared.schemas import ChatMessageRecord, ChatSessionSummary, Citation, Role


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _citations_to_json(citations: list[Citation]) -> str | None:
    if not citations:
        return None
    return json.dumps([asdict(c) for c in citations])


def _citations_from_json(raw: str | None) -> list[Citation]:
    if not raw:
        return []
    return [Citation(**row) for row in json.loads(raw)]


def _pending_action_to_json(pending_action: dict | None) -> str | None:
    if not pending_action:
        return None
    return json.dumps(pending_action)


def _pending_action_from_json(raw: str | None) -> dict | None:
    return json.loads(raw) if raw else None


class PostgresChatStore(ChatStore):
    """PostgreSQL adapter for chat sessions/messages. Same
    get_pool()/`self._connect()` pattern every other Postgres store in this
    codebase uses (PostgresMetadataDB, PostgresChunkStore)."""

    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = database_url or os.environ["METADATA_DATABASE_URL"]
        self._pool = get_pool(self.database_url)
        self._ensure_schema()

    def _connect(self):
        return self._pool.connection()

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(CHAT_SESSIONS_TABLE)
            conn.execute(CHAT_MESSAGES_TABLE)
            conn.commit()

    def get_recent_messages(self, chat_id: str, limit: int) -> list[ChatMessageRecord]:
        with self._connect() as conn:
            # Newest `limit` rows, then reversed back to chronological order --
            # the caller wants "the last N messages, oldest first" for prompt
            # assembly, not "the first N messages" of a possibly-long chat.
            rows = conn.execute(
                """
                SELECT role, text, citations, created_at, pending_action FROM chat_messages
                WHERE session_id = %(chat_id)s
                ORDER BY id DESC
                LIMIT %(limit)s
                """,
                {"chat_id": chat_id, "limit": limit},
            ).fetchall()
        return [
            ChatMessageRecord(
                role=Role(row["role"]),
                text=row["text"],
                citations=_citations_from_json(row["citations"]),
                created_at=row["created_at"],
                pending_action=_pending_action_from_json(row["pending_action"]),
            )
            for row in reversed(rows)
        ]

    def append_exchange(
        self,
        chat_id: str,
        question: str,
        answer_text: str,
        citations: list[Citation],
        title_hint: str,
        pending_action: dict | None = None,
    ) -> None:
        now = _utc_now()
        with self._connect() as conn:
            # Title is only ever set on INSERT -- DO UPDATE touches updated_at
            # alone, so a later message never overwrites the chat's name.
            conn.execute(
                """
                INSERT INTO chat_sessions (id, title, created_at, updated_at)
                VALUES (%(id)s, %(title)s, %(now)s, %(now)s)
                ON CONFLICT (id) DO UPDATE SET updated_at = EXCLUDED.updated_at
                """,
                {"id": chat_id, "title": derive_title(title_hint), "now": now},
            )
            conn.execute(
                """
                INSERT INTO chat_messages (session_id, role, text, citations, created_at, pending_action)
                VALUES
                    (%(chat_id)s, %(user_role)s, %(question)s, NULL, %(now)s, NULL),
                    (%(chat_id)s, %(assistant_role)s, %(answer)s, %(citations)s, %(now)s, %(pending_action)s)
                """,
                {
                    "chat_id": chat_id,
                    "user_role": Role.USER.value,
                    "question": question,
                    "assistant_role": Role.ASSISTANT.value,
                    "answer": answer_text,
                    "citations": _citations_to_json(citations),
                    "pending_action": _pending_action_to_json(pending_action),
                    "now": now,
                },
            )
            conn.commit()

    def list_sessions(self) -> list[ChatSessionSummary]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, title, created_at, updated_at FROM chat_sessions "
                "ORDER BY updated_at DESC"
            ).fetchall()
        return [
            ChatSessionSummary(
                id=row["id"],
                title=row["title"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def get_messages(self, chat_id: str) -> list[ChatMessageRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT role, text, citations, created_at, pending_action FROM chat_messages "
                "WHERE session_id = %(chat_id)s ORDER BY id ASC",
                {"chat_id": chat_id},
            ).fetchall()
        return [
            ChatMessageRecord(
                role=Role(row["role"]),
                text=row["text"],
                citations=_citations_from_json(row["citations"]),
                created_at=row["created_at"],
                pending_action=_pending_action_from_json(row["pending_action"]),
            )
            for row in rows
        ]

    def delete_session(self, chat_id: str) -> bool:
        with self._connect() as conn:
            result = conn.execute(
                "DELETE FROM chat_sessions WHERE id = %(chat_id)s", {"chat_id": chat_id}
            )
            conn.commit()
            return result.rowcount > 0
