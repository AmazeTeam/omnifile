from abc import ABC, abstractmethod

from omnifile.modules.shared.schemas import ChatMessageRecord, ChatSessionSummary, Citation


class ChatStore(ABC):
    """Persisted chat sessions and their messages -- backs Ask's multi-turn
    conversation memory and multi-chat tray. One implementation, reused
    unmodified by desktop (WorkerConfig.metadata_database_url) and cloud
    (each tenant's own database) -- there is no user/tenant column, the
    database connection itself is the isolation boundary."""

    @abstractmethod
    def get_recent_messages(self, chat_id: str, limit: int) -> list[ChatMessageRecord]:
        """The most recent ``limit`` messages for ``chat_id``, oldest first --
        the window AnswerService folds into the prompt as conversation
        history. Empty list for an unknown or empty chat, never an error."""

    @abstractmethod
    def append_exchange(
        self,
        chat_id: str,
        question: str,
        answer_text: str,
        citations: list[Citation],
        title_hint: str,
        pending_action: dict | None = None,
    ) -> None:
        """Record one question/answer exchange, creating the session first if
        this is its first message. ``title_hint`` (the raw question) is only
        used the first time -- an existing session's title is never
        overwritten by a later message. ``pending_action``, when given, is
        attached to the assistant message (see ChatMessageRecord) -- additive
        and defaulted, so every existing caller is unaffected."""

    @abstractmethod
    def list_sessions(self) -> list[ChatSessionSummary]:
        """Every chat, most recently updated first -- what the tray renders."""

    @abstractmethod
    def get_messages(self, chat_id: str) -> list[ChatMessageRecord]:
        """Full history for one chat, oldest first -- what the UI loads when
        switching to a previously-persisted chat."""

    @abstractmethod
    def delete_session(self, chat_id: str) -> bool:
        """Delete a chat and all its messages. Returns True if a session was
        actually removed."""
