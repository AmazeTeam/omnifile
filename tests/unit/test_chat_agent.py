"""ChatAgent: the tool-calling loop end to end, against fakes (no network).

Covers the properties the design docs promise:
- "hello" never calls search.
- A document question calls search once and the final answer cites [1].
- Two search calls in one turn get globally-unique markers (no collision).
- propose_organization never lets the model apply anything (no such tool
  exists to call).
- The tool-call round budget forces a final answer instead of looping forever.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterator

from omnifile.config.chat_agent import ChatAgentConfig
from omnifile.modules.agentic.application.chat_agent import ChatAgent
from omnifile.modules.agentic.application.plan_registry import PlanRegistry
from omnifile.modules.agentic.contracts.organization_agent import IOrganizationAgent
from omnifile.modules.agentic.domain.entities import ApprovalDecision, ExecutionReport, Plan, SchemeFolder
from omnifile.modules.conversation.contracts.chat_store import ChatStore
from omnifile.modules.generation.application.rag_answerer import RagAnswerer
from omnifile.modules.generation.contracts.llm_client import LLMClient
from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
from omnifile.modules.retrieval.contracts.search_interface import ISearchService
from omnifile.modules.shared.schemas import (
    Answer,
    BasicMetadata,
    ChatMessageRecord,
    Delta,
    LLMCapabilities,
    MetadataRecord,
    Query,
    Role,
    SearchResult,
    ToolCall,
)


class _ScriptedLLM(LLMClient):
    """Returns one scripted Answer per call, in order. Records every messages
    list it was given, so a test can assert on what the model actually saw."""

    def __init__(self, script: list[Answer], supports_tools: bool = True) -> None:
        self._script = list(script)
        self._supports_tools = supports_tools
        self.calls: list[list] = []
        # Parallel to .calls -- the `tools` argument each generate() call
        # actually received, so a test can assert a weak-tool-support model
        # was never even offered any (chat_nodes.agent's own gating).
        self.tools_offered: list[object] = []

    @property
    def capabilities(self) -> LLMCapabilities:
        return LLMCapabilities(max_context=6000, supports_tools=self._supports_tools)

    def generate(self, messages, tools=None) -> Answer:
        self.calls.append(messages)
        self.tools_offered.append(tools)
        return self._script.pop(0)

    def stream(self, messages) -> Iterator[Delta]:
        raise AssertionError("ChatAgent must not call stream() on the LLM")


class _FakeSearch(ISearchService):
    def __init__(self, results_by_query: dict[str, list[SearchResult]] | None = None,
                 default: list[SearchResult] | None = None) -> None:
        self._by_query = results_by_query or {}
        self._default = default if default is not None else []
        self.queries: list[Query] = []

    def search(self, query: Query) -> list[SearchResult]:
        self.queries.append(query)
        return list(self._by_query.get(query.text, self._default))

    def refresh(self) -> None:
        return None


class _FakeMetadataDB(MetadataDB):
    def upsert_basic(self, job_id, metadata) -> None: ...
    def upsert_inferred(self, job_id, metadata) -> None: ...
    def exists(self, job_id: str) -> bool:
        return True

    def delete_by_job_id(self, job_id: str) -> bool:
        return False

    def get_by_job_id(self, job_id: str) -> MetadataRecord | None:
        basic = BasicMetadata(path=None, name=None, extension=None, size_bytes=None,
                              created_at=None, last_modified=None)
        return MetadataRecord(job_id=job_id, basic=basic, inferred=None,
                              created_at=None, updated_at=None)

    def list_job_ids_by_path_prefix(self, prefix: str) -> list[str]:
        return []


class _FakeChatStore(ChatStore):
    def __init__(self) -> None:
        self.appended: list[tuple] = []

    def get_recent_messages(self, chat_id, limit):
        return []

    def append_exchange(self, chat_id, question, answer_text, citations, title_hint,
                         pending_action=None) -> None:
        self.appended.append((chat_id, question, answer_text, citations, title_hint, pending_action))

    def list_sessions(self):
        return []

    def get_messages(self, chat_id):
        return []

    def delete_session(self, chat_id) -> bool:
        return False


class _FakeOrganizationAgent(IOrganizationAgent):
    def __init__(self, plan: Plan) -> None:
        self._plan = plan

    def plan(self, folder: Path, goal=None, recursive=None) -> Plan:
        return self._plan

    def execute(self, plan, decision: ApprovalDecision) -> ExecutionReport:
        raise AssertionError("chat agent must never execute an organization plan")

    def undo(self, report: ExecutionReport) -> ExecutionReport:
        raise AssertionError("chat agent must never undo an organization plan")


def _result(job_id: str, text: str) -> SearchResult:
    return SearchResult(vector_id=1, job_id=job_id, chunk_index=0, text=text, score=0.9, rank=1)


def _build_agent(llm, search=None, chat_store=None, organization_plan=None, max_tool_rounds=4):
    rag = RagAnswerer(search or _FakeSearch(), llm, _FakeMetadataDB())
    org_factory = None
    registry = None
    if organization_plan is not None:
        registry = PlanRegistry()
        org_factory = lambda: _FakeOrganizationAgent(organization_plan)
    return ChatAgent(
        config=ChatAgentConfig(max_tool_rounds=max_tool_rounds),
        llm_client=llm,
        system_prompt="You are OmniFile.",
        rag_answerer=rag,
        organization_agent_factory=org_factory,
        plan_registry=registry,
        chat_store=chat_store,
    )


def test_greeting_never_calls_search():
    search = _FakeSearch()
    llm = _ScriptedLLM([Answer(text="Hello! How can I help?")])
    agent = _build_agent(llm, search=search)

    result = agent.answer("hello")

    assert result.text == "Hello! How can I help?"
    assert result.citations == []
    assert search.queries == []


def test_document_question_calls_search_and_cites_the_result():
    search = _FakeSearch(default=[_result("job-a", "Invoice total: $500")])
    llm = _ScriptedLLM([
        Answer(text="", tool_calls=[ToolCall(id="call_1", name="search", arguments={"query": "invoice total"})]),
        Answer(text="The invoice total is $500 [1]."),
    ])
    agent = _build_agent(llm, search=search)

    result = agent.answer("what's the invoice total?")

    assert "[1]" in result.text
    assert len(result.citations) == 1
    assert result.citations[0].job_id == "job-a"
    assert search.queries  # search really ran


def test_scoped_offtopic_question_refuses_without_calling_llm():
    """Real bug, found live: an attached image, asked "tell me about
    omnifile" (nothing to do with the image), got answered with a generic
    description of OmniFile's own features -- CHAT_SYSTEM_PROMPT says
    "answer directly... for anything you already know" and never mentions
    scope, so the model just never called search. scope_job_ids being set
    must force a real look regardless of what the question sounds like --
    an empty script proves the LLM is never even called for this turn."""
    search = _FakeSearch()  # empty results for everything
    llm = _ScriptedLLM([])  # any .generate() call is a bug -- nothing scripted
    agent = _build_agent(llm, search=search)

    result = agent.answer("tell me about omnifile", scope_job_ids=["job-x"])

    assert llm.calls == []
    assert result.text == "The 1 attached file doesn't contain enough information to answer this question."
    assert result.citations == []
    assert search.queries  # the forced search really ran


def test_scoped_ontopic_question_finds_and_cites_normally():
    """The forced search doesn't cost an extra LLM round trip when it finds
    something -- the model sees real context on its very first call."""
    search = _FakeSearch(default=[_result("job-a", "Invoice total: $500")])
    llm = _ScriptedLLM([Answer(text="The invoice total is $500 [1].")])
    agent = _build_agent(llm, search=search)

    result = agent.answer("what's the invoice total?", scope_job_ids=["job-a"])

    assert len(llm.calls) == 1
    assert "[1]" in result.text
    assert len(result.citations) == 1
    assert result.citations[0].job_id == "job-a"


def test_scoped_empty_list_also_forces_refusal():
    """job_ids=[] is a real, deliberate scope (every attached file/folder
    turned out unindexed), not the same as unscoped -- same force-search
    treatment, distinct refusal wording (see rag_answerer.py's
    _scope_refusal_text)."""
    llm = _ScriptedLLM([])
    agent = _build_agent(llm, search=_FakeSearch())

    result = agent.answer("tell me about omnifile", scope_job_ids=[])

    assert llm.calls == []
    assert result.text == (
        "None of the attached files or folders are indexed yet, so there's nothing to answer from."
    )


def test_unscoped_question_never_forces_a_search():
    """Regression guard alongside test_greeting_never_calls_search: an
    unscoped question that merely SOUNDS like it might need a document
    (unlike a bare greeting) still must not trigger a phantom forced call --
    force_search is keyed on scope_job_ids being set, nothing else."""
    search = _FakeSearch()
    llm = _ScriptedLLM([Answer(text="I can help with that -- what would you like to know?")])
    agent = _build_agent(llm, search=search)

    agent.answer("what's in my documents?")

    assert search.queries == []
    assert len(llm.calls) == 1


def test_tool_incapable_model_always_forces_search_even_for_a_greeting():
    """docs/agentic/chat_agent_plan.md §6's promised fallback, previously
    unimplemented: GenerationConfig.for_ollama()'s supports_tools=False
    means "this model degrades to the old always-search behavior", never
    "silently let it decide, badly" -- found live, a 7B local Ollama model
    offered the search tool anyway just free-associated a plausible-sounding
    "I don't have access to that" for a genuine document question, never
    once calling search."""
    search = _FakeSearch(default=[_result("job-a", "Five kittens in a basket.")])
    llm = _ScriptedLLM(
        [Answer(text="There are five kittens, per your documents [1].")],
        supports_tools=False,
    )
    agent = _build_agent(llm, search=search)

    result = agent.answer("hello")  # a bare greeting -- would normally never search

    assert search.queries  # forced search ran anyway
    assert "[1]" in result.text
    assert result.citations[0].job_id == "job-a"


def test_tool_incapable_model_is_never_offered_tool_definitions():
    """Not just "search runs first" -- the model must never be dangled tool
    definitions it's already been declared unreliable at using, on ANY
    round, or the same free-association failure could recur on a follow-up
    turn."""
    llm = _ScriptedLLM([Answer(text="Five kittens, per your documents [1].")], supports_tools=False)
    agent = _build_agent(llm, search=_FakeSearch(default=[_result("job-a", "Five kittens.")]))

    agent.answer("how many kittens are there")

    assert llm.tools_offered == [None]


def test_tool_capable_model_still_free_to_skip_search_when_unscoped():
    """Regression guard: the supports_tools=False fallback must not
    accidentally widen to tool-capable models -- test_greeting_never_calls_search
    already covers the default fixture; this pins the same thing down
    explicitly against a model constructed with supports_tools=True."""
    llm = _ScriptedLLM([Answer(text="Hello!")], supports_tools=True)
    agent = _build_agent(llm, search=_FakeSearch())

    agent.answer("hello")

    assert llm.tools_offered[0]  # a real, non-empty tool list was offered


def test_two_search_calls_in_one_turn_get_globally_unique_markers():
    search = _FakeSearch(
        results_by_query={
            "invoices": [_result("job-a", "Invoice total: $500")],
            "receipts": [_result("job-b", "Receipt total: $80")],
        }
    )
    llm = _ScriptedLLM([
        Answer(text="", tool_calls=[ToolCall(id="c1", name="search", arguments={"query": "invoices"})]),
        Answer(text="", tool_calls=[ToolCall(id="c2", name="search", arguments={"query": "receipts"})]),
        Answer(text="Invoices total $500 [1] and receipts total $80 [2]."),
    ])
    agent = _build_agent(llm, search=search)

    result = agent.answer("compare invoices and receipts")

    assert len(result.citations) == 2
    by_job = {c.job_id: c.marker for c in result.citations}
    assert by_job["job-a"] == "1"
    assert by_job["job-b"] == "2"
    # The second tool message the model saw must already use the remapped
    # marker "[3]" (continuing from the first call's "[1]"), not "[1]" again.
    second_tool_message_texts = [
        block.text for msg in llm.calls[-1] if msg.role == Role.TOOL for block in msg.content
    ]
    assert any("[2]" in t for t in second_tool_message_texts)


def test_propose_organization_never_lets_the_model_apply_anything(tmp_path):
    plan = Plan(
        folder=tmp_path, goal=None,
        scheme=[SchemeFolder(name="Invoices", rationale="financial docs", file_paths=[Path("a.pdf")])],
        moves=[], review=[],
    )
    llm = _ScriptedLLM([
        Answer(text="", tool_calls=[ToolCall(id="c1", name="propose_organization", arguments={"folder": str(tmp_path)})]),
        Answer(text="I'd suggest an Invoices folder -- review and apply it in the app when ready."),
    ])
    agent = _build_agent(llm, organization_plan=plan)

    result = agent.answer(f"organize {tmp_path}")

    assert result.pending_action is not None
    assert result.pending_action["kind"] == "organization_plan"
    assert "planId" in result.pending_action
    # No tool named apply_organization was ever offered or callable -- proven
    # structurally: _FakeOrganizationAgent.execute() raises if ever reached,
    # and this test reaching here without that exception is the proof.


def test_round_budget_forces_a_final_answer_instead_of_looping_forever():
    # The model asks for a tool every single time -- 10 scripted rounds, but
    # the budget is 2, so the graph must stop well before the script runs out.
    script = [
        Answer(text="", tool_calls=[ToolCall(id=f"c{i}", name="search", arguments={"query": "x"})])
        for i in range(10)
    ]
    llm = _ScriptedLLM(script)
    agent = _build_agent(llm, max_tool_rounds=2)

    result = agent.answer("keep searching forever")

    assert llm.calls  # it did run
    assert len(llm.calls) <= 3  # bounded, not 10
    assert result.text  # some answer was still produced, not a crash


def test_persists_the_exchange_when_a_chat_id_is_given():
    chat_store = _FakeChatStore()
    llm = _ScriptedLLM([Answer(text="hi there")])
    agent = _build_agent(llm, chat_store=chat_store)

    agent.answer("hello", chat_id="chat-1")

    assert len(chat_store.appended) == 1
    assert chat_store.appended[0][0] == "chat-1"


def test_stream_yields_the_same_final_text_as_answer():
    llm = _ScriptedLLM([Answer(text="a short answer")])
    agent = _build_agent(llm)

    streamed = agent.stream("hello")
    text = "".join(e.text for e in streamed if e.kind == "delta")

    assert text.strip() == "a short answer"
    assert streamed.answer.text == "a short answer"


def test_stream_emits_live_tool_call_and_tool_result_before_the_answer_text():
    search = _FakeSearch(default=[_result("job-a", "Invoice total: $500")])
    llm = _ScriptedLLM([
        Answer(text="", tool_calls=[ToolCall(id="call_1", name="search", arguments={"query": "invoice total"})]),
        Answer(text="The invoice total is $500 [1]."),
    ])
    agent = _build_agent(llm, search=search)

    events = list(agent.stream("what's the invoice total?"))
    kinds = [e.kind for e in events]

    # Both fire before any answer text, in call-then-result order.
    assert kinds.index("tool_call") < kinds.index("tool_result") < kinds.index("delta")

    call_event = next(e for e in events if e.kind == "tool_call")
    assert call_event.tool_call_id == "call_1"
    assert call_event.tool_name == "search"
    assert call_event.tool_arguments == {"query": "invoice total"}

    result_event = next(e for e in events if e.kind == "tool_result")
    assert result_event.tool_call_id == "call_1"
    assert result_event.tool_name == "search"
    assert result_event.tool_summary == "Found 1 result"


def test_stream_scoped_offtopic_question_emits_refusal_without_llm_call():
    llm = _ScriptedLLM([])
    agent = _build_agent(llm, search=_FakeSearch())

    events = list(agent.stream("tell me about omnifile", scope_job_ids=["job-x"]))
    kinds = [e.kind for e in events]

    assert kinds.index("tool_call") < kinds.index("tool_result") < kinds.index("delta")
    assert llm.calls == []
    text = "".join(e.text for e in events if e.kind == "delta")
    assert text.strip() == (
        "The 1 attached file doesn't contain enough information to answer this question."
    )


def test_stream_emits_a_tool_result_summary_for_zero_search_results():
    llm = _ScriptedLLM([
        Answer(text="", tool_calls=[ToolCall(id="call_1", name="search", arguments={"query": "nothing"})]),
        Answer(text="I couldn't find anything about that in your documents."),
    ])
    agent = _build_agent(llm, search=_FakeSearch())

    result_event = next(e for e in agent.stream("anything?") if e.kind == "tool_result")

    assert result_event.tool_summary == "No results found"


def test_stream_emits_a_tool_result_summary_for_an_organization_proposal(tmp_path):
    plan = Plan(
        folder=tmp_path, goal=None,
        scheme=[
            SchemeFolder(name="Invoices", rationale="financial docs", file_paths=[Path("a.pdf")]),
            SchemeFolder(name="Photos", rationale="images", file_paths=[Path("b.png")]),
        ],
        moves=[], review=[],
    )
    llm = _ScriptedLLM([
        Answer(text="", tool_calls=[ToolCall(id="c1", name="propose_organization", arguments={"folder": str(tmp_path)})]),
        Answer(text="Here's a proposal -- review and apply it yourself."),
    ])
    agent = _build_agent(llm, organization_plan=plan)

    result_event = next(e for e in agent.stream(f"organize {tmp_path}") if e.kind == "tool_result")

    assert result_event.tool_summary == "Proposed 2 folders"
