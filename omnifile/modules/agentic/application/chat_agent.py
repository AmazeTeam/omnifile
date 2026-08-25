"""ChatAgent: drives the tool-calling loop behind IChatAgent.

Builds a fresh SearchTool/ProposeOrganizationTool/graph per call -- mirroring
how apps/api/routes/organize.py builds a fresh OrganizationAgent per
analysis, for the same reason: this turn's history and scope_job_ids are
request-scoped, and a tool needs them bound before it can run (see
docs/agentic/chat_agent_interfaces.md §7). The LLM client, RagAnswerer, and
organization-agent factory are the only things built once, by
application/factory.py's build_chat_agent, and reused across calls.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from omnifile.modules.agentic.application.chat_deps import ChatAgentDeps
from omnifile.modules.agentic.application.chat_graph import build_chat_graph
from omnifile.modules.agentic.contracts.chat_agent import (
    ChatAnswer,
    ChatStreamEvent,
    IChatAgent,
    StreamedChatAnswer,
)
from omnifile.modules.agentic.domain.citation_pool import renumber_for_display
from omnifile.modules.agentic.tools.propose_organization_tool import (
    ProposeOrganizationTool,
)
from omnifile.modules.agentic.tools.search_tool import SearchTool
from omnifile.modules.agentic.tools.tool_registry import ToolRegistry
from omnifile.modules.generation.domain.grounding import (
    UNGROUNDED_REFUSAL,
    assess,
    repair_directive,
)
from omnifile.modules.generation.domain.injection import sanitize_untrusted_text
from omnifile.modules.shared.schemas import Message, Role, TextContent

if TYPE_CHECKING:
    from typing import Callable

    from omnifile.config.chat_agent import ChatAgentConfig
    from omnifile.modules.agentic.application.plan_registry import PlanRegistry
    from omnifile.modules.agentic.contracts.organization_agent import IOrganizationAgent
    from omnifile.modules.conversation.contracts.chat_store import ChatStore
    from omnifile.modules.generation.application.rag_answerer import RagAnswerer
    from omnifile.modules.generation.contracts.llm_client import LLMClient

_MARKER = re.compile(r"\[(\d+)\]")


class ChatAgent(IChatAgent):
    def __init__(
        self,
        config: "ChatAgentConfig",
        llm_client: "LLMClient",
        system_prompt: str,
        rag_answerer: "RagAnswerer",
        organization_agent_factory: "Callable[[], IOrganizationAgent] | None",
        plan_registry: "PlanRegistry | None",
        chat_store: "ChatStore | None" = None,
        history_window: int = 10,
    ) -> None:
        self._config = config
        self._llm = llm_client
        self._system_prompt = system_prompt
        self._rag = rag_answerer
        self._organization_agent_factory = organization_agent_factory
        self._plan_registry = plan_registry
        self._chat_store = chat_store
        self._history_window = history_window

    # -- public --------------------------------------------------------

    def answer(
        self, question: str, top_k: int | None = None, chat_id: str | None = None,
        scope_job_ids: list[str] | None = None,
    ) -> ChatAnswer:
        history = self._history_messages(chat_id)
        graph = self._build_graph(history, scope_job_ids, top_k)
        final_state = graph.invoke(self._initial_state(question, history, scope_job_ids))
        result = self._finalize(final_state)
        self._persist_exchange(chat_id, question, result)
        return result

    def stream(
        self, question: str, top_k: int | None = None, chat_id: str | None = None,
        scope_job_ids: list[str] | None = None,
    ) -> StreamedChatAnswer:
        """Drives LangGraph's own step-by-step ``stream()`` (not ``invoke()``)
        so tool_call/tool_result events reach the caller live, while the turn
        is still running -- see ChatStreamEvent's docstring. Only the final
        answer text is chunked after the fact rather than truly streamed
        token by token; everything before it is real, live progress."""
        history = self._history_messages(chat_id)
        graph = self._build_graph(history, scope_job_ids, top_k)
        initial_state = self._initial_state(question, history, scope_job_ids)
        streamed = StreamedChatAnswer(_deltas=iter([]))
        streamed._deltas = self._events(graph, initial_state, chat_id, question, streamed)
        return streamed

    def _initial_state(
        self, question: str, history: list[Message], scope_job_ids: list[str] | None
    ) -> dict:
        return {
            "messages": [
                Message(role=Role.SYSTEM, content=[TextContent(text=self._system_prompt)]),
                *history,
                Message(role=Role.USER, content=[TextContent(text=question)]),
            ],
            "rounds_remaining": self._config.max_tool_rounds,
            # See chat_graph.py's conditional entry / chat_nodes.forced_search.
            # Two independent reasons to force the first search rather than
            # leave it to the model's judgment:
            #   - A real scope, OR the deliberate empty-list "scoped to
            #     nothing" state (Query.job_ids's own docstring) -- an
            #     attached file/folder must always be consulted, regardless
            #     of what the question sounds like (found live: an attached
            #     image, asked "tell me about omnifile", answered from the
            #     system prompt's own self-description without ever
            #     touching the attachment).
            #   - The configured model doesn't support tool-calling
            #     reliably (GenerationConfig.supports_tools=False, the
            #     for_ollama() preset) -- docs/agentic/chat_agent_plan.md §6
            #     promises this degrades to "the current always-search
            #     behavior" (RagAnswerer's old unconditional retrieve()),
            #     not "silently never searching" -- which is exactly what
            #     happened live before this fix: offered a tool it can't be
            #     trusted to call, a 7B local model just free-associated a
            #     plausible-sounding "I couldn't find anything" instead of
            #     ever running a real search. chat_nodes.agent() also stops
            #     offering tool definitions to such a model for any later
            #     round in the same turn, for the same reason.
            # An unscoped question against a tool-capable model is the only
            # case left unforced -- today's model-decides behavior, unchanged.
            "force_search": scope_job_ids is not None or not self._llm.capabilities.supports_tools,
        }

    def _events(self, graph, initial_state, chat_id, question, streamed):
        seen_events = 0
        final_state = initial_state
        for state in graph.stream(initial_state, stream_mode="values"):
            final_state = state
            tool_events = state.get("tool_events", [])
            for event in tool_events[seen_events:]:
                if event["kind"] == "call":
                    yield ChatStreamEvent(
                        kind="tool_call", tool_call_id=event["callId"],
                        tool_name=event["name"], tool_arguments=event["arguments"],
                    )
                else:
                    yield ChatStreamEvent(
                        kind="tool_result", tool_call_id=event["callId"],
                        tool_name=event["name"], tool_summary=event["summary"],
                    )
            seen_events = len(tool_events)

        result = self._finalize(final_state)
        self._persist_exchange(chat_id, question, result)
        streamed.answer = result
        for word in result.text.split(" "):
            yield ChatStreamEvent(kind="delta", text=word + " ")

    # -- graph construction ----------------------------------------------

    def _build_graph(
        self, history: list[Message], scope_job_ids: list[str] | None, top_k: int | None
    ):
        tools = [SearchTool(self._rag, history=history, scope_job_ids=scope_job_ids,
                             top_k=top_k or self._config.search_top_k)]
        if self._organization_agent_factory is not None and self._plan_registry is not None:
            tools.append(
                ProposeOrganizationTool(self._organization_agent_factory, self._plan_registry)
            )
        deps = ChatAgentDeps(
            config=self._config, llm_client=self._llm, tool_registry=ToolRegistry(tools),
        )
        return build_chat_graph(deps)

    # -- finalize: grounding validation + display renumbering ------------

    def _finalize(self, final_state: dict) -> ChatAnswer:
        text = final_state.get("final_text") or (
            "I wasn't able to finish that within the allowed number of steps -- "
            "could you rephrase or try again?"
        )
        pool: dict = final_state.get("citation_pool", {})
        warnings = list(final_state.get("warnings", []))
        pending_action = final_state.get("pending_action")

        if not pool:
            # No search happened this turn -- nothing to validate a citation
            # against, and nothing was ever promised as evidence.
            return ChatAnswer(text=text, warnings=warnings, pending_action=pending_action)

        valid = set(pool)
        verdict = assess(text, valid)
        if not verdict.ok and not self._is_refusal(text):
            repaired = self._llm.generate([
                *final_state["messages"],
                Message(role=Role.ASSISTANT, content=[TextContent(text=sanitize_untrusted_text(text))]),
                Message(role=Role.USER, content=[TextContent(text=repair_directive(verdict, valid))]),
            ]).text
            if self._is_refusal(repaired):
                return ChatAnswer(text=repaired, warnings=warnings, pending_action=pending_action)
            if assess(repaired, valid).ok:
                text = repaired
            else:
                return ChatAnswer(text=UNGROUNDED_REFUSAL, warnings=warnings, pending_action=pending_action)

        display_text, citations, old_to_new = renumber_for_display(text, pool, self._rag.path_for)
        conflict_warnings = self._conflict_warnings(final_state.get("conflicts", []), old_to_new)
        return ChatAnswer(
            text=display_text, citations=citations,
            warnings=warnings + conflict_warnings, pending_action=pending_action,
        )

    @staticmethod
    def _is_refusal(text: str) -> bool:
        return UNGROUNDED_REFUSAL.rstrip(".").lower() in text.lower()

    @staticmethod
    def _conflict_warnings(conflicts: list, old_to_new: dict[str, str]) -> list[str]:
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

    # -- history -----------------------------------------------------------

    def _history_messages(self, chat_id: str | None) -> list[Message]:
        """Prior turns as LLM messages -- same rules as AnswerService's own
        version (sanitized, markers stripped from non-user turns): history is
        conversation context, never evidence. See that class's docstring for
        the full rationale; duplicated here rather than shared because it is
        the only piece the two classes have in common."""
        if self._chat_store is None or chat_id is None:
            return []
        messages: list[Message] = []
        for record in self._chat_store.get_recent_messages(chat_id, limit=self._history_window):
            text = sanitize_untrusted_text(record.text)
            if record.role != Role.USER:
                text = _MARKER.sub("", text)
            messages.append(Message(role=record.role, content=[TextContent(text=text)]))
        return messages

    def _persist_exchange(self, chat_id: str | None, question: str, result: ChatAnswer) -> None:
        if self._chat_store is None or chat_id is None:
            return
        self._chat_store.append_exchange(
            chat_id, question=question, answer_text=result.text,
            citations=result.citations, title_hint=question,
            pending_action=result.pending_action,
        )
