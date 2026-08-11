"""The answering orchestrator (public entry point of the generation layer).

Pipeline: condense (chat history -> standalone retrieval query) -> retrieve
-> build context (budgeted) -> build prompt -> LLM -> renumber + resolve
citations -> Answer. Owns the behaviours a component list doesn't capture:
renumbering the model's [n] markers from retrieval rank to reading order and
resolving them back to real document sources, and -- when a chat_id is
given -- folding prior turns from the same chat into the prompt, rewriting
the retrieval query so a follow-up like "is it computationally intensive?"
searches on what "it" actually means, and persisting the new exchange once
it completes.

Retrieved documents are preferred but not mandatory: the system prompt
(prompt_builder.py) tells the model to answer from the passages when they
help and fall back to its own general knowledge, clearly labelled, when they
don't -- this service never hard-refuses before calling the LLM. When
retrieval finds nothing at all, the resulting Answer is still real (may be a
general-knowledge answer) but tagged ``finish_reason="no_context"`` so the UI
can still offer "search your documents instead" alongside it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Iterator

from omnifile.modules.generation.application.context_builder import ContextBuilder
from omnifile.modules.generation.application.prompt_builder import PromptBuilder
from omnifile.modules.generation.application.query_condenser import QueryCondenser
from omnifile.modules.generation.domain.injection import sanitize_untrusted_text
from omnifile.modules.shared.schemas import Answer, Citation, Delta, Message, Query, Role, TextContent

if TYPE_CHECKING:
    from omnifile.modules.conversation.contracts.chat_store import ChatStore
    from omnifile.modules.generation.contracts.llm_client import LLMClient
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService
    from omnifile.modules.shared.schemas import SearchResult

# Matches the "[3]" citation markers the model is instructed to use.
_MARKER = re.compile(r"\[(\d+)\]")


@dataclass
class StreamedAnswer:
    """Iterate for live text deltas; read ``.answer`` once iteration finishes.

    Streaming yields text as it arrives, but citations can only be resolved from
    the complete answer -- so the final Answer (text + citations) is populated
    when the delta stream is exhausted.
    """

    _deltas: Iterator[Delta]
    _resolve: "callable"
    answer: Answer | None = None

    def __iter__(self) -> Iterator[Delta]:
        parts: list[str] = []
        for delta in self._deltas:
            parts.append(delta.text)
            yield delta
        text = "".join(parts)
        self.answer = self._resolve(text)


class AnswerService:
    def __init__(
        self,
        search_service: "ISearchService",
        llm_client: "LLMClient",
        metadata_db: "MetadataDB",
        hardened: bool = True,
        chat_store: "ChatStore | None" = None,
        history_window: int = 10,
    ) -> None:
        """``hardened=False`` disables prompt-injection defences end to end.

        Only a test-mode build can reach this: apps/api gates the Settings
        toggle behind OMNIFILE_ENABLE_INJECTION_DEMO, and the UI control behind
        VITE_ENABLE_INJECTION_DEMO. It exists so the demo can show the real
        vulnerable behaviour side by side with the protected one, not as an
        operational setting -- there is no legitimate reason to serve real
        answers with it off.

        ``chat_store`` is optional: every existing caller/test that doesn't
        pass a ``chat_id`` to answer()/stream() gets today's stateless
        behaviour unchanged. It is a stateless injected collaborator like
        ``search_service``/``metadata_db`` -- this service is a long-lived
        singleton (desktop: one per process; cloud: one per tenant, cached
        for the process lifetime), so it must never hold per-conversation
        data itself; all of that lives in the store, keyed by chat_id.
        """
        self._search = search_service
        self._llm = llm_client
        self._metadata_db = metadata_db
        self._hardened = hardened
        self._chat_store = chat_store
        self._history_window = history_window
        self._prompt_builder = PromptBuilder(hardened=hardened)
        # Same LLM client, a different prompt -- see query_condenser.py.
        self._condenser = QueryCondenser(llm_client)
        self._path_cache: dict[str, str | None] = {}

    def answer(self, question: str, top_k: int = 5, chat_id: str | None = None) -> Answer:
        """Non-streaming: return the complete answer with resolved citations."""
        prep = self._prepare(question, top_k, chat_id)
        llm_answer = self._llm.generate(prep.messages)
        text, citations = self._renumber_and_resolve(llm_answer.text, prep.sources)
        result = Answer(
            text=text,
            citations=citations,
            finish_reason="no_context" if prep.no_context else llm_answer.finish_reason,
            prompt_tokens=llm_answer.prompt_tokens,
            completion_tokens=llm_answer.completion_tokens,
            warnings=prep.warnings,
        )
        self._persist_exchange(chat_id, question, result)
        return result

    def stream(self, question: str, top_k: int = 5, chat_id: str | None = None) -> StreamedAnswer:
        """Streaming: iterate the result for text deltas, then read ``.answer``.

        The renumbering below only ever touches the *final* Answer, never the
        live deltas -- deltas are already on their way to the client as the
        model writes them, so a marker can't be renumbered until the whole
        answer (and therefore every marker's first-appearance order) is
        known. The streamed text may briefly show retrieval-rank numbers
        before snapping to reading-order ones once done; same one-time
        settle the citations list itself already does (empty during
        streaming, populated at the end).
        """
        prep = self._prepare(question, top_k, chat_id)

        def _resolve(text: str) -> Answer:
            renumbered_text, citations = self._renumber_and_resolve(text, prep.sources)
            result = Answer(
                text=renumbered_text,
                citations=citations,
                finish_reason="no_context" if prep.no_context else "stop",
                warnings=prep.warnings,
            )
            self._persist_exchange(chat_id, question, result)
            return result

        return StreamedAnswer(_deltas=self._llm.stream(prep.messages), _resolve=_resolve)

    # -- internals ---------------------------------------------------------

    def _prepare(self, question: str, top_k: int, chat_id: str | None) -> "_Prepared":
        history = self._history_messages(chat_id)
        # Retrieval runs on a standalone rewrite of the question (a no-op
        # when there's no history), not the raw follow-up -- see
        # query_condenser.py for why "is it computationally intensive?"
        # needs this to find the right passages at all. The *answering*
        # prompt below still gets the original question; only the search
        # query is rewritten.
        retrieval_query = self._condenser.condense(question, history)
        results = self._search.search(Query(text=retrieval_query, top_k=top_k))

        built = ContextBuilder(self._llm.capabilities, hardened=self._hardened).build(
            results
        )
        messages = self._prompt_builder.build(question, built.blocks, history=history)
        return _Prepared(
            messages=messages,
            sources=built.sources,
            warnings=self._injection_warnings(built.flagged, built.sources),
            no_context=not results,
        )

    def _history_messages(self, chat_id: str | None) -> list[Message]:
        """Prior turns from this chat, as LLM messages -- empty if there's no
        store, no chat_id, or nothing recorded yet (a brand-new chat).

        Historical USER turns are sanitized the same way the current
        question is (prompt_builder.py does the same for the reason stated
        there: a question can be pasted from somewhere else). Historical
        ASSISTANT turns are this service's own prior output, not attacker-
        controlled, so they pass through unsanitized.
        """
        if self._chat_store is None or chat_id is None:
            return []
        records = self._chat_store.get_recent_messages(chat_id, limit=self._history_window)
        messages: list[Message] = []
        for record in records:
            text = (
                sanitize_untrusted_text(record.text)
                if record.role == Role.USER
                else record.text
            )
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

    def _injection_warnings(
        self, flagged: dict[str, list[str]], sources: dict[str, "SearchResult"]
    ) -> list[str]:
        """One user-facing advisory naming the documents that tried to give orders.

        Reported per source document rather than per chunk: a single injected
        PDF split across several retrieved chunks is one problem the user needs
        to look at, not four. The passage markers are included so the citation
        the user is reading can be matched to the warning.
        """
        if not flagged:
            return []
        by_path: dict[str, list[str]] = {}
        for marker in sorted(flagged, key=int):
            result = sources.get(marker)
            # Filename, not the absolute path. Citations next to this warning
            # already show bare filenames, and a warning is the message most
            # likely to be screenshotted or pasted into a support ticket --
            # "C:\Users\<name>\..." carries the account name and directory
            # layout to wherever that lands. The full path is still one click
            # away on the citation itself.
            full_path = self._path_for(result.job_id) if result else None
            label = Path(full_path).name if full_path else None
            by_path.setdefault(label or "an indexed document", []).append(marker)
        return [
            f"Passage(s) {', '.join(markers)} from {path} contain "
            "instruction-like text. It was treated as data, not followed, but "
            "review the source before trusting related claims."
            for path, markers in by_path.items()
        ]

    def _renumber_and_resolve(
        self, text: str, sources: dict[str, "SearchResult"]
    ) -> tuple[str, list[Citation]]:
        """Rewrite the model's [n] markers to reading order, then resolve them.

        ContextBuilder numbers passages by retrieval rank (best match first),
        and the model cites whichever of those it actually used -- so an
        answer that only drew on the 3rd- and 6th-best passages cites them as
        [3] and [6]. Correct, but confusing to read as "[1]... [2]" never
        appearing at all. This renumbers markers by the order they first
        appear in the answer, so the first citation mentioned is always [1],
        the second distinct one [2], and so on -- both in the returned text
        and in the citations list, which is returned in that same order.

        Degrades gracefully: a marker the model invents (not in ``sources``)
        is left untouched in the text and never turned into a citation, and
        an answer with no markers simply yields no citations -- never an
        error. Open models follow the citation instruction less reliably
        than frontier models, so none of this can be load-bearing.
        """
        old_to_new: dict[str, str] = {}
        for marker in _MARKER.findall(text):
            if marker in sources and marker not in old_to_new:
                old_to_new[marker] = str(len(old_to_new) + 1)

        def _renumber(match: re.Match) -> str:
            new_marker = old_to_new.get(match.group(1))
            return f"[{new_marker}]" if new_marker else match.group(0)

        renumbered_text = _MARKER.sub(_renumber, text)

        citations = [
            Citation(
                marker=new_marker,
                vector_id=sources[old_marker].vector_id,
                job_id=sources[old_marker].job_id,
                path=self._path_for(sources[old_marker].job_id),
                page_number=sources[old_marker].page_number,
                section_title=sources[old_marker].section_title,
                source_kind=sources[old_marker].source_kind,
                image_index=sources[old_marker].image_index,
                score=sources[old_marker].score,
            )
            for old_marker, new_marker in old_to_new.items()
        ]
        return renumbered_text, citations

    def _path_for(self, job_id: str) -> str | None:
        if job_id not in self._path_cache:
            record = self._metadata_db.get_by_job_id(job_id)
            path = record.basic.path if record and record.basic else None
            self._path_cache[job_id] = str(path) if path else None
        return self._path_cache[job_id]


@dataclass
class _Prepared:
    messages: list = field(default_factory=list)
    sources: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)
    no_context: bool = False
