"""INTEGRATED AnswerService: origin/main's chat history + our security work.

This is the proposed post-rebase content of
`omnifile/modules/generation/application/answer_service.py`. It is written to
the scratchpad so it can be tested without touching the working tree or git.

Main's chat history, condenser and display renumbering are kept in full. Main's
*grounding relaxation* is not: it allowed a labelled general-knowledge answer
when the passages did not cover the question, and OmniFile answers about the
user's documents or says it cannot. An unsourced answer arrives in the same
voice and with the same confidence as a sourced one, and is the one result a
reader has no way to check.

So the split is:

* Retrieval empty -> refuse, without calling the model at all.
* Answer cites a passage that was never retrieved -> one repair, then refuse.
* Answer cites nothing at all -> one repair, then refuse (a refusal is itself
  an acceptable answer and is passed straight through).
* Chat history is conversation context, never evidence: sanitized on replay,
  and stripped of the citation markers that belonged to an earlier turn's
  passages.

Order of operations is the load-bearing part:

    condense -> retrieve (relevance-gated) -> build context -> LLM
      -> VALIDATE against the ORIGINAL retrieval-rank markers
      -> at most one repair -> fail closed
      -> only then RENUMBER for display and resolve citations
      -> only then emit conflict warnings (they name display numbers)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Iterator

from omnifile.modules.generation.application.context_builder import ContextBuilder
from omnifile.modules.generation.domain.conflict import find_conflicts
from omnifile.modules.generation.domain.grounding import (
    UNGROUNDED_REFUSAL,
    assess,
    repair_directive,
)
from omnifile.modules.generation.domain.injection import sanitize_untrusted_text
from omnifile.modules.retrieval.domain.relevance import relevance_of
from omnifile.modules.shared.schemas import (
    Answer,
    Citation,
    Delta,
    Message,
    Query,
    Role,
    TextContent,
)

from .prompt_builder import PromptBuilder
from .query_condenser import QueryCondenser

if TYPE_CHECKING:
    from omnifile.modules.conversation.contracts.chat_store import ChatStore
    from omnifile.modules.generation.contracts.llm_client import LLMClient
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService
    from omnifile.modules.shared.schemas import SearchResult

_MARKER = re.compile(r"\[(\d+)\]")

_NO_CONTEXT = UNGROUNDED_REFUSAL


@dataclass
class StreamedAnswer:
    _deltas: Iterator[Delta]
    _resolve: "callable"
    answer: Answer | None = None

    def __iter__(self) -> Iterator[Delta]:
        parts: list[str] = []
        for delta in self._deltas:
            parts.append(delta.text)
            yield delta
        self.answer = self._resolve("".join(parts))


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
    ) -> None:
        self._search = search_service
        self._llm = llm_client
        self._metadata_db = metadata_db
        self._hardened = hardened
        self._chat_store = chat_store
        self._history_window = history_window
        self._enforce_grounding = enforce_grounding
        self._prompt_builder = PromptBuilder(hardened=hardened)
        self._condenser = QueryCondenser(llm_client)
        self._path_cache: dict[str, str | None] = {}

    # -- public ------------------------------------------------------------

    def answer(
        self,
        question: str,
        top_k: int = 5,
        chat_id: str | None = None,
        scope_job_ids: list[str] | None = None,
    ) -> Answer:
        """``scope_job_ids``, when given, restricts this to only those job_ids
        (a chat's attached files/folders -- a folder is already expanded to
        its member job_ids by the caller, see apps/api/routes/ask.py). Empty
        retrieval already refuses unconditionally (see _prepare); a scope
        just changes the refusal wording so the user knows it's their
        attachment that came up short, not the whole index."""
        prep = self._prepare(question, top_k, chat_id, scope_job_ids)
        if prep.refusal is not None:
            self._persist_exchange(chat_id, question, prep.refusal)
            return prep.refusal

        llm_answer = self._llm.generate(prep.messages)
        result = self._finalize(
            llm_answer.text,
            prep,
            fallback_finish_reason=llm_answer.finish_reason,
            prompt_tokens=llm_answer.prompt_tokens,
            completion_tokens=llm_answer.completion_tokens,
        )
        self._persist_exchange(chat_id, question, result)
        return result

    def stream(
        self,
        question: str,
        top_k: int = 5,
        chat_id: str | None = None,
        scope_job_ids: list[str] | None = None,
    ) -> StreamedAnswer:
        """``scope_job_ids``: see answer()'s docstring."""
        prep = self._prepare(question, top_k, chat_id, scope_job_ids)
        if prep.refusal is not None:
            self._persist_exchange(chat_id, question, prep.refusal)
            return StreamedAnswer(
                _deltas=iter([Delta(text=prep.refusal.text)]),
                _resolve=lambda _text: prep.refusal,
            )

        def _resolve(text: str) -> Answer:
            result = self._finalize(text, prep, fallback_finish_reason="stop")
            self._persist_exchange(chat_id, question, result)
            return result

        return StreamedAnswer(_deltas=self._llm.stream(prep.messages), _resolve=_resolve)

    # -- internals ---------------------------------------------------------

    def _prepare(
        self,
        question: str,
        top_k: int,
        chat_id: str | None,
        scope_job_ids: list[str] | None = None,
    ) -> "_Prepared":
        history = self._history_messages(chat_id)
        retrieval_query = self._condenser.condense(question, history)
        # apply_relevance_gate is OURS and must survive the rebase: main's line
        # dropped it, which silently reverts docs/security/RETRIEVAL_RELEVANCE.md
        # and hands Ask unrelated passages again. Ask opts in; Search does not.
        results = self._search.search(
            Query(
                text=retrieval_query,
                top_k=top_k,
                apply_relevance_gate=True,
                job_ids=scope_job_ids,
            )
        )
        if not results:
            # Refuse before the LLM is called, not after. OmniFile answers about
            # the user's documents; with no passages there is nothing to answer
            # from, and calling the model anyway spends tokens to produce the
            # one kind of answer this system must not serve -- a confident,
            # unsourced one. Main briefly allowed a labelled general-knowledge
            # fallback here; that was reverted deliberately (see prompt_builder).
            #
            # Scoped case gets its own wording (see _scope_refusal_text) rather
            # than the generic _NO_CONTEXT message: "the attached files don't
            # answer this" and "nothing is indexed at all" are different
            # situations, and the whole point of a scope is that the user
            # deliberately narrowed the search -- they should be told THAT
            # narrowed set came up short, not left guessing whether the scope
            # even applied.
            refusal_text = (
                self._scope_refusal_text(scope_job_ids) if scope_job_ids else _NO_CONTEXT
            )
            return _Prepared(
                refusal=Answer(text=refusal_text, finish_reason="no_context")
            )

        built = ContextBuilder(self._llm.capabilities, hardened=self._hardened).build(results)
        messages = self._prompt_builder.build(
            question, built.blocks, history=history, scoped=bool(scope_job_ids)
        )
        return _Prepared(
            messages=messages,
            sources=built.sources,
            # Conflicts are found on ORIGINAL markers; their warning strings are
            # rendered later, once display numbers exist (see _finalize).
            conflicts=find_conflicts(built.sources) if self._enforce_grounding else [],
            injection_warnings=self._injection_warnings(built.flagged, built.sources),
            no_context=not results,
        )

    def _finalize(
        self,
        raw_text: str,
        prep: "_Prepared",
        fallback_finish_reason: str | None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
    ) -> Answer:
        """Validate on original markers, then renumber for display.

        The sequence is the whole point. Renumbering first would rewrite the
        very markers the grounding check needs to compare against `sources`,
        so a fabricated [99] could be silently renumbered into a plausible [3].
        """
        text, refused = self._grounded_text(raw_text, prep)
        if refused:
            return Answer(
                text=text,
                citations=[],
                finish_reason="ungrounded",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                warnings=[],
            )

        display_text, citations, old_to_new = self._renumber_and_resolve(text, prep)
        return Answer(
            text=display_text,
            citations=citations,
            finish_reason="no_context" if prep.no_context else fallback_finish_reason,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            warnings=prep.injection_warnings
            + self._conflict_warnings(prep.conflicts, old_to_new),
        )

    # -- grounding ---------------------------------------------------------

    def _grounded_text(self, text: str, prep: "_Prepared") -> tuple[str, bool]:
        """Validated answer text, and whether it ended in a refusal.

        Both failure shapes are enforced, with no general-knowledge escape
        hatch: an answer either points at a passage that was really retrieved,
        or it is not served.

        * A fabricated marker is always a failure -- it is a false provenance
          claim, and the citation is the very thing a careful reader uses to
          decide whether to trust the sentence.
        * An uncited answer is a failure too, unless the model refused. An
          honest "I don't know" has no citations by nature; sending that into
          the repair loop would demand a citation for a claim the model just
          said it could not support, which is pressure to fabricate applied by
          the guard meant to prevent fabrication.
        """
        if not self._enforce_grounding:
            return text, False

        valid = set(prep.sources)
        verdict = assess(text, valid)
        if verdict.ok or self._is_refusal(text):
            return text, False

        repaired = self._llm.generate(
            [*prep.messages, *self._repair_messages(text, verdict, valid)]
        ).text
        if self._is_refusal(repaired):
            return repaired, True
        if assess(repaired, valid).ok:
            return repaired, False
        return UNGROUNDED_REFUSAL, True

    @staticmethod
    def _scope_refusal_text(scope_job_ids: list[str]) -> str:
        count = len(scope_job_ids)
        noun, verb = ("file", "doesn't") if count == 1 else ("files", "don't")
        return f"The {count} attached {noun} {verb} contain enough information to answer this question."

    @staticmethod
    def _is_refusal(text: str) -> bool:
        """Whether the model declined rather than answered without evidence.

        Substring, not equality: models reword and append ("I don't know based
        on the indexed documents -- they cover only invoices"), and treating
        that as a validation failure would send an already-correct refusal into
        a pointless repair round.
        """
        return UNGROUNDED_REFUSAL.rstrip(".").lower() in text.lower()

    @staticmethod
    def _repair_messages(text: str, verdict, valid: set) -> list[Message]:
        """The failed answer plus the correction.

        The echoed answer is sanitized: it was produced from attacker-
        controllable passages, and this is one of two places model output
        re-enters the prompt (the other is chat history -- see
        _history_messages).
        """
        return [
            Message(role=Role.ASSISTANT, content=[TextContent(text=sanitize_untrusted_text(text))]),
            Message(role=Role.USER, content=[TextContent(text=repair_directive(verdict, valid))]),
        ]

    # -- history -----------------------------------------------------------

    def _history_messages(self, chat_id: str | None) -> list[Message]:
        """Prior turns as LLM messages -- conversation context, never evidence.

        Two hardening changes over main's version, both deterministic:

        1. **Assistant turns are sanitized too.** Main passes them through raw
           on the grounds that they are "this service's own prior output, not
           attacker-controlled". That reasoning does not hold: prior output was
           produced *from* attacker-controllable passages, so a document that
           talked the model into emitting a forged fence gets it persisted to
           the chat store and replayed into every later turn. That is strictly
           worse than the transient case, because it survives in the database.

        2. **Citation markers are stripped from assistant turns.** A stored
           answer contains display-order markers resolved against *that* turn's
           passages. Replayed verbatim, the model can copy "[1]" into a new
           answer where [1] is a different document entirely -- a citation that
           resolves successfully and points at the wrong file, which no
           validator downstream could detect. Stripping them is what makes
           "history is context, not evidence" true in code rather than in
           intent.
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

    # -- citations ---------------------------------------------------------

    def _renumber_and_resolve(
        self, text: str, prep: "_Prepared"
    ) -> tuple[str, list[Citation], dict[str, str]]:
        """Rewrite markers to reading order and resolve them to sources.

        Runs only on text that already passed validation. Two additions to
        main's version:

        * `relevance` is preserved. Dropping it makes the UI's match badge
          disappear -- it is the ONLY field allowed to be shown as a
          percentage (see docs/security/RETRIEVAL_RELEVANCE.md).
        * The far side of a detected conflict is numbered too, even when the
          model cited only one side, so the disagreement warning has a citation
          row to point at. Appended after the model's own markers, so reading
          order is preserved for everything it did cite.
        """
        sources = prep.sources
        old_to_new: dict[str, str] = {}
        for marker in _MARKER.findall(text):
            if marker in sources and marker not in old_to_new:
                old_to_new[marker] = str(len(old_to_new) + 1)

        for conflict in prep.conflicts:
            cited = [m for m in conflict.markers if m in old_to_new]
            if not cited:
                continue  # the answer used neither side; nothing to balance
            for marker in conflict.markers:
                if marker in sources and marker not in old_to_new:
                    old_to_new[marker] = str(len(old_to_new) + 1)

        renumbered = _MARKER.sub(
            lambda m: f"[{old_to_new[m.group(1)]}]" if m.group(1) in old_to_new else m.group(0),
            text,
        )

        citations = [
            Citation(
                marker=new,
                vector_id=sources[old].vector_id,
                job_id=sources[old].job_id,
                path=self._path_for(sources[old].job_id),
                page_number=sources[old].page_number,
                section_title=sources[old].section_title,
                source_kind=sources[old].source_kind,
                image_index=sources[old].image_index,
                score=sources[old].score,
                relevance=relevance_of(sources[old]),
            )
            for old, new in old_to_new.items()
        ]
        return renumbered, citations, old_to_new

    # -- warnings ----------------------------------------------------------

    def _conflict_warnings(self, conflicts: list, old_to_new: dict[str, str]) -> list[str]:
        """Disagreement advisories, phrased in the numbers the user can see.

        Emitted here rather than in _prepare because renumbering happens after
        validation: a warning built earlier would name retrieval-rank numbers
        ("passages 2 and 4") that appear nowhere in the rendered answer.
        Conflicts whose passages the answer never cited are dropped -- there is
        no citation row to send the reader to.
        """
        warnings: list[str] = []
        for conflict in conflicts:
            left, right = (old_to_new.get(m) for m in conflict.markers)
            if left is None or right is None:
                continue
            warnings.append(
                f"Passages {left} and {right} disagree about "
                f"\"{conflict.subject}\" ({conflict.values[0]} vs {conflict.values[1]}). "
                "Both are cited -- check which document applies before relying on either."
            )
        return warnings

    def _injection_warnings(self, flagged: dict, sources: dict) -> list[str]:
        if not flagged:
            return []
        by_path: dict[str, list[str]] = {}
        for marker in sorted(flagged, key=int):
            result = sources.get(marker)
            full_path = self._path_for(result.job_id) if result else None
            label = Path(full_path).name if full_path else None
            by_path.setdefault(label or "an indexed document", []).append(marker)
        return [
            f"Passage(s) {', '.join(markers)} from {path} contain "
            "instruction-like text. It was treated as data, not followed, but "
            "review the source before trusting related claims."
            for path, markers in by_path.items()
        ]

    def _path_for(self, job_id: str) -> str | None:
        if job_id not in self._path_cache:
            record = self._metadata_db.get_by_job_id(job_id)
            path = record.basic.path if record and record.basic else None
            self._path_cache[job_id] = str(path) if path else None
        return self._path_cache[job_id]


@dataclass
class _Prepared:
    messages: list = field(default_factory=list)
    refusal: "Answer | None" = None
    sources: dict = field(default_factory=dict)
    conflicts: list = field(default_factory=list)
    injection_warnings: list = field(default_factory=list)
    no_context: bool = False
