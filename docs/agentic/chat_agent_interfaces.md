# Chat Agent — Interfaces, State & File Layout

**Status:** **Implemented**, same footing as
[organization_agent_interfaces.md](organization_agent_interfaces.md) now —
the shapes below shipped close to as designed. Real names differ in a few
small, mechanical ways from the original proposal (noted inline where it
matters): `ChatState` (not `ChatAgentState`), `ChatAnswer`/`StreamedChatAnswer`
in `contracts/chat_agent.py` rather than reusing generation's bare `Answer`
(needed a `pending_action` slot Answer doesn't have), and citation-pool
merging lives in `domain/citation_pool.py` rather than inline in the tools
node. Where this document and the code disagree, the code wins.
**Companion to:** [chat_agent_plan.md](chat_agent_plan.md) (architecture, rationale, safety model).

---

## 1. Public port

```python
# contracts/chat_agent.py   (proposed)
class IChatAgent(ABC):
    @abstractmethod
    def answer(
        self, question: str, chat_id: str | None = None,
        scope_job_ids: list[str] | None = None,
    ) -> "Answer":
        """Run the tool-calling loop to completion; return the final answer."""

    @abstractmethod
    def stream(
        self, question: str, chat_id: str | None = None,
        scope_job_ids: list[str] | None = None,
    ) -> "StreamedTurn":
        """Same, incremental — yields tool-activity + text events; see §6."""
```

Deliberately the same shape `AnswerService.answer()`/`.stream()` already
has (`omnifile/apps/api/routes/ask.py` barely changes) — this is a drop-in
replacement for what `/ask` calls, not a new API surface for the route
layer.

---

## 2. Wire format additions (`modules/shared/schemas.py`)

```python
# (proposed additions)
class Role(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"                       # NEW — a tool's result, fed back to the LLM

@dataclass
class ToolCall:
    """One invocation the model asked for."""
    id: str                             # provider's call id, threaded back on the result
    name: str
    arguments: dict                     # already-parsed JSON args

@dataclass
class ToolResult:
    """A completed tool call's outcome, rendered as a Role.TOOL message."""
    call_id: str
    name: str
    content: str                        # what the LLM sees — a compact text summary
    # Structured payload for the API layer / frontend (plan cards, citations),
    # never sent to the LLM directly — only `content` is.
    payload: dict | None = None

@dataclass
class ToolDefinition:
    """What a tool looks like to the LLM: name, description, JSON-schema params."""
    name: str
    description: str
    parameters: dict                    # JSON schema, e.g. {"type": "object", "properties": {...}}
```

`Answer` gains one field, additive:

```python
@dataclass
class Answer:
    text: str
    citations: list[Citation] = field(default_factory=list)
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    warnings: list[str] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)   # NEW — empty unless the model asked to call something
```

`Message.content` already accepts a list of `ContentBlock`s and needs no
shape change for tool messages — a `Role.TOOL` message just carries a
`TextContent` built from `ToolResult.content`. Keeping the tool result out of
`Message` as a distinct type (rather than inventing a `ToolContent` block)
avoids touching `_render_content()` in `openai_compatible.py` for every
existing call site.

---

## 3. `LLMClient` port — tool calling

```python
# contracts/llm_client.py   (proposed change)
class LLMClient(ABC):
    @property
    @abstractmethod
    def capabilities(self) -> LLMCapabilities: ...

    @abstractmethod
    def generate(
        self, messages: list[Message], tools: list[ToolDefinition] | None = None,
    ) -> Answer:
        """``tools=None`` behaves exactly as today. When given, the returned
        Answer may carry ``tool_calls`` instead of (or alongside prose) text —
        callers must check ``tool_calls`` before treating ``text`` as final."""

    @abstractmethod
    def stream(self, messages: list[Message]) -> Iterator[Delta]:
        """Unchanged signature — tool-calling turns are not streamed token-
        by-token; see §6 for how streaming composes with the loop."""
```

`OpenAICompatibleClient.generate()` passes `tools=[...]` (converted to the
OpenAI function-calling JSON shape) and `tool_choice="auto"` when `tools` is
given, and reads `choice.message.tool_calls` back into `Answer.tool_calls`.
`capabilities.supports_tools` stops being a hardcoded `False` — it needs a
real source. Simplest correct option: a field on `GenerationConfig`
(`supports_tools: bool`, defaulted per known-good model families, override-
able in Settings) rather than a runtime capability probe against the
provider, since probing costs a live call and providers don't expose this
cleanly. Flagged as a decision for implementation time, not resolved here.

---

## 4. Tools

```python
# contracts/tool.py   (existing ITool, extended)
class ITool(ABC):
    name: str
    description: str

    @abstractmethod
    def definition(self) -> ToolDefinition:
        """JSON-schema shape sent to the LLM."""

    @abstractmethod
    def run(self, **kwargs: Any) -> ToolResult: ...
```

`ITool` already exists ([contracts/tool.py](../../omnifile/modules/agentic/contracts/tool.py))
with `run()`; `definition()` is the one addition needed to make a tool
self-describing to an LLM instead of only callable by name.

```python
# tools/search_tool.py   (proposed)
class SearchTool(ITool):
    name = "search"
    description = (
        "Search the user's indexed documents. Call this only when answering "
        "requires information from their files -- not for greetings, small "
        "talk, or questions you can answer without their documents."
    )
    def __init__(self, rag_answerer: "RagAnswerer") -> None: ...
    def run(self, query: str) -> ToolResult: ...
        # -> condenses (using turn history), relevance-gated search, builds
        #    context, returns passages as ToolResult.content (compact) +
        #    ToolResult.payload (full Citation objects for the final answer's
        #    grounding validation and the API response)

# tools/propose_organization_tool.py   (proposed)
class ProposeOrganizationTool(ITool):
    name = "propose_organization"
    description = (
        "Analyze a folder and propose how to organize it into subfolders. "
        "Read-only -- moves nothing. Use when the user asks what's in a "
        "folder, whether it needs organizing, or asks you to organize it "
        "(this call only plans; actually moving files requires the user's "
        "explicit click in the UI on the plan this returns)."
    )
    def __init__(self, organization_agent: "IOrganizationAgent", plan_registry: "PlanRegistry") -> None: ...
    def run(self, folder: str, recursive: bool | None = None) -> ToolResult: ...
        # -> organization_agent.plan(folder, recursive=recursive);
        #    plan_registry.remember(agent, plan) for the SAME planId scheme
        #    apps/api/routes/organize.py already uses;
        #    ToolResult.payload carries {planId, scheme, warnings, summary}
```

`RagAnswerer` is `AnswerService`'s RAG internals (condense/retrieve/build/
grounding), extracted so both `SearchTool` and any direct `/search`-style
caller can use them without going through the tool-calling loop. Exact
extraction boundary (new class vs. exposing existing private methods) is an
implementation-time call — flagged, not decided here.

`tool_registry.py` ([currently an empty stub](../../omnifile/modules/agentic/tools/tool_registry.py))
becomes a small `list[ITool] → dict[name, ITool]` lookup used by the `tools`
graph node to dispatch a `ToolCall.name` to the right `ITool.run()`.

---

## 5. Graph state

```python
# domain/chat_state.py   (proposed)
class ChatState(TypedDict, total=False):
    chat_id: str | None
    scope_job_ids: list[str] | None

    messages: list[Message]             # full turn history incl. tool messages, LLM-visible
    tool_calls_remaining: int           # loop budget, decremented per round trip

    final_text: str | None              # set once the agent node returns no tool_calls
    citations: list[Citation]           # accumulated from search tool results this turn
    pending_action: dict | None         # {kind: "organization_plan", planId, summary} or None
    warnings: list[str]
```

---

## 6. Graph assembly (shape only)

```python
# application/chat_graph.py   (proposed)
def build_chat_graph(deps: "ChatAgentDeps"):
    g = StateGraph(ChatState)
    g.add_node("agent", nodes.agent(deps))     # LLMClient.generate(messages, tools=...)
    g.add_node("tools", nodes.tools(deps))     # dispatch ToolCalls via tool_registry

    g.set_entry_point("agent")
    g.add_conditional_edges("agent", _route_on_tool_calls, {
        "call_tools": "tools",
        "done": END,
    })
    g.add_edge("tools", "agent")
    return g.compile()   # no checkpointer needed -- no interrupt in this graph;
                          # unlike Organization, nothing here pauses for a human
```

No `interrupt()` here — that's the point of §5 in the plan doc. The
approval pause lives entirely in the *organization* graph
(`organization_graph.py`, unchanged), reached only through
`propose_organization_tool` calling `IOrganizationAgent.plan()`, which
returns normally (it doesn't interrupt — `plan()` already runs the
organization graph to its own interrupt and back out, see
`OrganizationAgent.plan()` in
[agent.py:39](../../omnifile/modules/agentic/application/agent.py)). The chat
graph never touches that interrupt; it just receives the `Plan` `plan()`
already hands back.

`_route_on_tool_calls` checks `state["tool_calls_remaining"]` in addition to
whether the last `agent` output carried `tool_calls` — a model that keeps
requesting tools past the budget is routed to `END` with whatever text it
has, rather than looping forever.

---

## 7. Composition root

```python
# application/factory.py   (proposed, mirrors build_organization_agent's shape)
def build_chat_agent(
    worker_config, generation_config=None, *,
    llm_client=None, rag_answerer=None, organization_agent=None,
    plan_registry=None, chat_store=None,
) -> IChatAgent:
    llm_client = llm_client or OpenAICompatibleClient(generation_config or GenerationConfig())
    rag_answerer = rag_answerer or build_rag_answerer(worker_config, generation_config)  # generation module
    tools = [SearchTool(rag_answerer)]
    if organization_agent is not DISABLED:   # omitted entirely for cloud, see plan doc §8
        tools.append(ProposeOrganizationTool(
            organization_agent or build_organization_agent(worker_config, ...),
            plan_registry,
        ))
    ...
```

Cloud's factory call simply never constructs `ProposeOrganizationTool` —
same `DISABLED`-sentinel pattern `build_organization_agent` already
established, reused rather than reinvented.

---

## 8. Required changes outside the chat-agent code itself

All three shipped as Option A in every case below.

### Change 1 — promote the pending-plan registry out of `organize.py`

**Why:** `apps/api/routes/organize.py` currently holds `_plans` as a
module-level `OrderedDict`, private to that route file. For a plan produced
by `propose_organization_tool` (called from the chat agent) to later be
applicable via the existing `POST /organize/apply`, both the route and the
tool need to read/write the *same* registry instance.
**Options:**
- **(A, recommended)** Extract `_PendingPlan`/`_remember`/`_pending` into a
  small `PlanRegistry` class (e.g. `apps/api_shared/plan_registry.py` or
  `modules/agentic/application/plan_registry.py`), constructed once on
  `app.state` and injected into both the route (via `Depends`) and the chat
  agent's factory. Behavior (bounded `OrderedDict`, `404` on eviction)
  carries over unchanged — this is a location/ownership change, not a
  semantics change.
- (B) Give the chat agent's tool a second, independent registry and make
  `POST /organize/apply` check both. Rejected: two registries for one
  concept is exactly the kind of divergence that tends to grow a second,
  slightly different safety model over time.
**Owner:** whoever picks up Phase 2 of the roadmap.

### Change 2 — `ChatStore` gains pending-action persistence

**Why:** a chat-originated organization plan needs to survive a reload —
decided with the user in the design discussion, not optional.
**Options:**
- **(A, recommended)** Add a nullable `pending_action jsonb` column to the
  chat messages table (`ALTER TABLE ... ADD COLUMN IF NOT EXISTS` — per
  `CLAUDE.md`, `CREATE TABLE IF NOT EXISTS` alone cannot add a column to an
  existing table). `ChatMessageRecord` gains a matching optional field.
  `ChatStore.append_exchange` gains an optional `pending_action: dict | None`
  parameter, additive and defaulted, so every existing caller is unaffected.
- (B) A separate `pending_plans` table keyed by `chat_id`/`message_id`.
  More normalized, more migration surface for a feature that's one small
  optional payload per message. Not recommended for v1.
**Owner:** conversation-module + Phase 4 of the roadmap.

### Change 3 — `RagAnswerer` extraction from `AnswerService`

**Why:** `AnswerService` currently owns the RAG pipeline *and* the top-level
answer/stream API `/ask` calls directly. The chat agent's `search` tool
needs the pipeline half without the top-level half (no unconditional call,
no top-level grounding wrap — grounding now happens once, on the chat
agent's final synthesized text, not per tool call).
**Options:**
- **(A, recommended)** Extract condense/retrieve/build-context into a
  `RagAnswerer` used by both `SearchTool` and (kept for compatibility)
  `AnswerService` itself if any direct non-chat caller still needs the old
  all-in-one shape. Grounding/citation/conflict/injection logic moves to
  wherever the chat agent finalizes text — likely a method on `IChatAgent`'s
  implementation, invoked once per turn using whatever `search` tool results
  entered this turn's state.
- (B) Keep `AnswerService` as-is and have `SearchTool` call
  `AnswerService.answer()` directly, accepting the double grounding-pass
  cost (tool call validates, then the chat agent's final text validates
  again). Simpler, but redundant and confusing about which validation is
  authoritative. Not recommended.
**Owner:** generation-module + Phase 1 of the roadmap.

---

## 9. Testing surface (as shipped)

| Test | What it proves | Fakes used |
|---|---|---|
| `test_openai_compatible_client.py` (extended) | Sends `tools=`, parses `tool_calls` back, degrades malformed arguments to `{}`, round-trips a replayed assistant tool-call message | fake OpenAI-shaped client |
| `test_search_tool.py` | Passages returned without ever calling the LLM to synthesize; payload carries the source pool; scope_job_ids forwarded | fake search/LLM/metadata |
| `test_propose_organization_tool.py` | Wraps `plan()` faithfully; never calls `execute()`/`undo()` (the fake raises if either is reached); registers into `PlanRegistry` | fake `IOrganizationAgent` |
| `test_chat_agent.py` | "hello" never calls search; a document question calls search and cites `[1]`; two search calls in one turn get globally-unique markers (`[1]`/`[2]`, not colliding `[1]`s); propose_organization surfaces `pending_action` and the fake's `execute()` is structurally unreachable; the round budget forces a bounded number of LLM calls; the exchange persists when a `chat_id` is given | scripted fake `LLMClient`, real `RagAnswerer`/`ChatAgent` |
| `test_chat_store.py` (extended) | `pending_action` round-trips on the assistant message only, defaults to `None` when not given | real Postgres (skipped without one) |

No test needs a live LLM or a live provider — same principle Organization's
test suite already established. `test_chat_graph.py`/`test_chat_agent_e2e.py`
as separately-named files didn't end up necessary — the graph's routing and
the end-to-end properties are both covered inside `test_chat_agent.py`
instead, exercised through the public `ChatAgent`/`IChatAgent` surface rather
than the graph internals directly.

---

## 10. Summary

- **One public port** (`IChatAgent`), same `answer()`/`stream()` shape
  `AnswerService` already exposes to `/ask` — low-friction swap at the route
  layer.
- **Two tools in v1**, both read-only: `search` (RAG, extracted from
  `AnswerService`) and `propose_organization` (thin wrapper over the
  existing, unchanged `IOrganizationAgent.plan()`).
- **No new mutation path.** Applying an organization plan stays exactly the
  existing `POST /organize/apply` behind an explicit UI click; the chat
  agent gains a second way to *reach* that same door, not a new door.
- **Three additive outside-module changes**: promote the plan registry to
  something shared, give `ChatStore` an optional pending-action payload,
  extract `RagAnswerer` from `AnswerService`. None are breaking; all are
  flagged for a decision at implementation time.
- **LangGraph, again** — but a plain agent↔tools loop, no `interrupt()` of
  its own; the one interrupt that matters (Organization's) stays exactly
  where it already lives, one layer down, reached through a tool call rather
  than duplicated.
