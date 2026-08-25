"""AnswerService: chat history + persistence around RagAnswerer.

The RAG pipeline itself (condense -> retrieve, relevance-gated -> build
context -> LLM -> validate grounding -> renumber/resolve citations -> emit
conflict warnings) lives in RagAnswerer now (rag_answerer.py) -- this class
adds exactly one thing on top: turning a chat_id into resolved history before
the call, and persisting the exchange after. It exists so /ask's contract
doesn't change while the RAG internals become reusable by the chat agent's
search tool (modules/agentic/tools/search_tool.py), which needs the same
pipeline without a chat_id or persistence -- see
docs/agentic/chat_agent_interfaces.md §8 "RagAnswerer extraction".

Order of operations note (still true, now inside RagAnswerer):

    condense -> retrieve (relevance-gated) -> build context -> LLM
      -> VALIDATE against the ORIGINAL retrieval-rank markers
      -> at most one repair -> fail closed
      -> only then RENUMBER for display and resolve citations
      -> only then emit conflict warnings (they name display numbers)
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from omnifile.modules.generation.application.rag_answerer import RagAnswerer, StreamedAnswer
from omnifile.modules.generation.domain.injection import sanitize_untrusted_text
from omnifile.modules.shared.schemas import Answer, Message, Role, TextContent

if TYPE_CHECKING:
    from omnifile.config.retrieval import RetrievalConfig
    from omnifile.modules.conversation.contracts.chat_store import ChatStore
    from omnifile.modules.generation.contracts.llm_client import LLMClient
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService

_MARKER = re.compile(r"\[(\d+)\]")

__all__ = ["AnswerService", "StreamedAnswer"]


class AnswerService:
    def __init__(
        self,
        search_service: "ISearchService",
        llm_client: "LLMClient",
        metadata_db: "MetadataDB",
        hardened: bool = True,
        chat_store: "ChatStore | None" = None,
        history_window: int = 10,
        enforce_grounding: bool = True,
        retrieval_config: "RetrievalConfig | None" = None,
    ) -> None:
        self._rag = RagAnswerer(
            search_service, llm_client, metadata_db,
            hardened=hardened, enforce_grounding=enforce_grounding,
            retrieval_config=retrieval_config,
        )
        self._chat_store = chat_store
        self._history_window = history_window

    # -- public ------------------------------------------------------------

    def answer(
        self,
        question: str,
        top_k: int = 5,
        chat_id: str | None = None,
        scope_job_ids: list[str] | None = None,
    ) -> Answer:
        history = self._history_messages(chat_id)
        result = self._rag.answer(question, top_k=top_k, history=history, scope_job_ids=scope_job_ids)
        self._persist_exchange(chat_id, question, result)
        return result

    def stream(
        self,
        question: str,
        top_k: int = 5,
        chat_id: str | None = None,
        scope_job_ids: list[str] | None = None,
    ) -> StreamedAnswer:
        history = self._history_messages(chat_id)
        streamed = self._rag.stream(question, top_k=top_k, history=history, scope_job_ids=scope_job_ids)
        if streamed.answer is not None:
            # A refusal: known synchronously, may never be iterated. Persist
            # now rather than deferring to a resolve that might not run.
            self._persist_exchange(chat_id, question, streamed.answer)
            return streamed

        # Wrap the resolver so the exchange still gets persisted once the
        # stream is exhausted, without RagAnswerer knowing chat_id exists.
        inner_resolve = streamed._resolve

        def _resolve(text: str) -> Answer:
            result = inner_resolve(text)
            self._persist_exchange(chat_id, question, result)
            return result

        streamed._resolve = _resolve
        return streamed

    # -- history -------------------------------------------------------

    def _history_messages(self, chat_id: str | None) -> list[Message]:
        """Prior turns as LLM messages -- conversation context, never evidence.

        1. **Assistant turns are sanitized too.** Prior output was produced
           *from* attacker-controllable passages, so a document that talked
           the model into emitting a forged fence gets it persisted to the
           chat store and replayed into every later turn otherwise.

        2. **Citation markers are stripped from assistant turns.** A stored
           answer's markers are resolved against *that* turn's passages;
           replayed verbatim the model can copy "[1]" into a new answer where
           [1] is a different document entirely.
        """
        if self._chat_store is None or chat_id is None:
            return []
        messages: list[Message] = []
        for record in self._chat_store.get_recent_messages(chat_id, limit=self._history_window):
            text = sanitize_untrusted_text(record.text)
            if record.role != Role.USER:
                text = _MARKER.sub("", text)
            messages.append(Message(role=record.role, content=[TextContent(text=text)]))
        return messages

    def _persist_exchange(self, chat_id: str | None, question: str, answer: Answer) -> None:
        if self._chat_store is None or chat_id is None:
            return
        self._chat_store.append_exchange(
            chat_id,
            question=question,
            answer_text=answer.text,
            citations=answer.citations,
            title_hint=question,
        )
