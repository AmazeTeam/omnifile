# Chat Agent — Design Plan (LangGraph, tool-calling)

**Status:** **Implemented (backend).** Every phase in the roadmap (§10) is
built: the wire format, `LLMClient` tool-calling, `RagAnswerer` extraction,
`SearchTool`, the shared `PlanRegistry`, `ProposeOrganizationTool`, the chat
graph (`chat_graph.py`/`chat_nodes.py`/`chat_agent.py`), `ChatStore`'s
`pending_action` persistence, and `/ask` on both desktop and cloud now go
through `IChatAgent` instead of `AnswerService` directly. **Not yet done:**
the frontend does not render `pendingAction` from the `done` SSE frame as a
clickable plan card yet — `/organize/apply` and `ApplyOrganizationDialog`
already work unchanged, but nothing in `apps/ui` surfaces a chat-originated
`planId` to them yet. That is the one remaining piece of §7/§5's flow. Two
implementation-time decisions the design left open were resolved during
build, both confirmed with the user first: applying a plan always requires a
real UI click (never LLM-mediated — see §2.3, so no `apply_organization` tool
exists at all), and multiple `search` calls in one turn get globally
renumbered markers (`modules/agentic/domain/citation_pool.py`), not capped to
one call. Read this file for the *why*; read the code where the two disagree,
same convention [organization_agent_plan.md](organization_agent_plan.md)
established.
**Companion:** [chat_agent_interfaces.md](chat_agent_interfaces.md) — contracts, state, exact files, and the changes required outside `modules/agentic`.

---

## 1. The problem, precisely

Today, `POST /ask` always runs the same pipeline regardless of what was
asked: `condense → search (relevance-gated) → build context → generate`
(`AnswerService.answer()`,
[answer_service.py:111](../../omnifile/modules/generation/application/answer_service.py)).
Asking "hello" still condenses a query, embeds it, hits the vector store and
BM25, and only then generates a reply. There is no point in that pipeline
where the system decides *whether* to search — search is a precondition the
code enforces, not an option the model has.

The ask: make retrieval a **tool** the model chooses to call, only when
answering actually requires looking at the user's documents. Give it a
second tool — proposing a folder organization — so a user can ask about a
messy folder conversationally and, if they like what they hear, tell
OmniFile to organize it from the same chat, without switching to the
Library UI.

This is not a wrapper around the existing pipeline. It is a different
control flow: today the code decides what runs; going forward, the model
decides, and the code enforces what it's allowed to decide.

---

## 2. What actually has to change (confirmed by reading the code, not assumed)

Three things in the current codebase assume "no tool calling exists." Each
is a real constraint, not a nice-to-have:

1. **The wire format has no concept of a tool call.** `Role` is
   `SYSTEM | USER | ASSISTANT` only. `Answer` has no `tool_calls` field.
   `LLMCapabilities.supports_tools` already exists as a field
   ([schemas.py:261](../../omnifile/modules/shared/schemas.py)) — every
   adapter hardcodes it `False`. `OpenAICompatibleClient.generate()` never
   passes `tools=` to the underlying `openai` SDK call, even though Groq and
   Ollama both speak OpenAI-compatible tool calling under it. Nothing here
   is new infrastructure — it's finishing a port that was already shaped for
   this and never wired up.

2. **Grounding/citation enforcement is currently a property of the whole
   turn, not of retrieval.** `AnswerService._grounded_text()` validates the
   model's output against `prep.sources` and refuses an ungrounded claim —
   correct, and it stays. But it currently assumes retrieval *always ran*.
   Once "hello" can be answered without a search, that validation has to
   become a property of **the search tool's own result**, applied only on
   turns where the tool was actually invoked. A turn with no tool call has
   no sources to be grounded against and isn't a RAG answer — it shouldn't
   be run through citation validation at all.

3. **The organization agent's approval gate is a hard, structural
   invariant** — "no mutation reachable without an explicit approval step"
   — reinforced across most of the Organization changelog entries and
   restated in every doc that touches it. Exposing "move these files" as
   something an LLM can decide to do from chat text would be a real
   regression of that invariant: a crafted document or an ambiguous reply
   becomes a path to real file moves. **Resolution, decided with the user
   before writing this doc:** the chat agent never gets a tool that moves
   anything. It gets a **read-only** `propose_organization` tool (wraps
   `IOrganizationAgent.plan()`, which itself moves nothing). Applying a plan
   stays exactly what it is today — `POST /organize/apply`, triggered by a
   real click on `ApplyOrganizationDialog` — entirely outside the tool-calling
   loop. The chat agent can describe a plan and hand the user a `planId`; it
   cannot act on it.

---

## 3. The graph

A second `StateGraph`, next to `organization_graph.py`, not a merge with it.
Standard ReAct shape: one node calls the LLM with tool definitions: a
conditional edge either executes the requested tool(s) and loops back, or
ends the turn.

```mermaid
flowchart TD
    U([user message]) --> A[agent: LLM call with tool defs]
    A -->|no tool_calls| END([end turn: final text])
    A -->|tool_calls present| T[tools: execute requested tool/s]
    T --> A
```

**Node responsibilities:**

| Node | Does | Calls |
|---|---|---|
| `agent` | Sends history + the new message + tool definitions to `LLMClient.generate()`. Reads back either a final text answer or one/more `ToolCall`s. | `LLMClient` (provider-agnostic, same port Organization uses) |
| `tools` | Executes each requested `ToolCall` against the tool registry, appends a `ToolResult` message per call, loops back to `agent` | `search_tool`, `propose_organization_tool` |

A loop counter caps how many agent↔tools round trips one turn can take
(mirrors `AgentConfig.max_files`-style bounding already used for
Organization) — a model that keeps calling tools without converging must not
be able to run indefinitely.

**Only two tools ship in v1:**

| Tool | Read/write | Wraps |
|---|---|---|
| `search` | read-only | The RAG internals currently inside `AnswerService` (condense → relevance-gated retrieve → build context), scoped per call, not per turn |
| `propose_organization` | read-only (**plans, never executes**) | `IOrganizationAgent.plan()` — the exact same call `POST /organize` already makes |

No `apply_organization` tool exists. This is deliberate and structural, not
an omission — see §2.3 and §5.

---

## 4. `search` — what changes inside `AnswerService`

The RAG-specific logic in `AnswerService` (condense, relevance gate, context
build, grounding/citation validation, conflict detection, injection
warnings) is correct and stays — but it moves from wrapping *the whole
answer* to being **the search tool's implementation**, invoked once per tool
call:

- The tool receives the current question (or the condensed form — condensing
  still needs conversation history, so the tool needs `chat_id`/history
  access, same as today).
- It returns retrieved passages (or "nothing relevant found") as a
  `ToolResult`, which becomes a `tool` message the `agent` node sees on its
  next LLM call.
- Grounding validation (`_grounded_text`) runs on the **final** synthesized
  answer, scoped against whatever sources actually entered the conversation
  via `search` tool results this turn — not against nothing, the way an
  un-scoped validation would break on a "hello" turn with no sources at all.
- Citation renumbering/resolution stays exactly as it is, just triggered
  from the point where the agent node produces its final text rather than
  unconditionally.

This is the part of the refactor with the most surface area, because
`_grounded_text`, `_renumber_and_resolve`, and the conflict/injection warning
logic are all currently written assuming `prep.sources` exists. They need to
run conditionally, only when this turn actually called `search`.

**What stays completely outside this change:** relevance gating itself
(`docs/security/RETRIEVAL_RELEVANCE.md`), the image-caption floor, the
scope-job-ids restriction (attached files/folders — becomes a parameter the
`search` tool call carries, exactly like `Query.job_ids` today), and every
prompt-injection hardening measure already built into `AnswerService`.

### 4.1 `search` can also filter — the piece `filter_registry.py` was built for

Search gained an extensible filter system (file type, size, modified/indexed
date, folder — `modules/retrieval/domain/filter_registry.py`) in a change
merged from `main` after this agent's initial build; that module's own
docstring named "a future LLM tool-calling integration" as the reason its
`GET /search/filters` discovery endpoint exists, and explicitly left building
that integration out of scope. It's in scope now: `search`'s `ToolDefinition`
is **generated from `FILTER_REGISTRY`** (`modules/agentic/tools/
search_tool.py`), not hand-written, so a field added to the registry becomes
usable by the model with no change to this file. `source_type` is excluded —
it's listed in the registry purely for the discovery endpoint's benefit
(see that module's docstring) and isn't a pre-fusion filter `Query.filters`
actually accepts. The tool validates a requested filter's field against that
same offered set *before* calling `RagAnswerer.retrieve()`, so a model that
tries `source_type` anyway (or any unknown field) gets an actionable
"invalid filter" message back as the tool result — not an exception that
aborts the turn, and not `Query.__post_init__`'s rejection surfacing two
calls away from anything that could explain it.

---

## 5. `propose_organization` and the approval boundary

```mermaid
sequenceDiagram
    participant U as User (chat)
    participant CA as Chat agent (LangGraph)
    participant OA as IOrganizationAgent
    participant UI as Frontend
    participant API as POST /organize/apply

    U->>CA: "what's in my Downloads folder, is it a mess?"
    CA->>CA: agent decides to call propose_organization
    CA->>OA: plan(folder)
    OA-->>CA: Plan (scheme, moves, planId) — nothing moved
    CA-->>U: natural-language description + a rendered plan card (planId attached)
    U->>UI: clicks "Apply" on the plan card
    UI->>API: POST /organize/apply {planId}
    API->>OA: execute(plan, approved)
    OA-->>API: ExecutionReport
    API-->>UI: moved/skipped/failed
```

The right half of that diagram (click → `/organize/apply`) is **already
built** — `ApplyOrganizationDialog`, `POST /organize/apply`, the `_plans`
registry in `apps/api/routes/organize.py`. The chat agent's only new
responsibility is producing a `planId` the same way the existing "Organize"
UI button does, and getting it in front of the user as something clickable.
No new mutation path is created; an existing one gains a second entry point.

**One structural consequence:** the `_plans` registry that holds a pending
`Plan` between analyze and apply currently lives as a module-level dict
inside `apps/api/routes/organize.py`. For a chat-originated plan to be
applicable through the same `POST /organize/apply` endpoint, both the route
and the `propose_organization` tool need to write into **the same**
registry instance. This needs to be promoted out of the route module into
something both can hold a reference to (see the interfaces doc, §8).

**Persistence, decided with the user:** the pending plan (planId + a short
summary) is persisted alongside the chat message in `ChatStore`, not just
held in the SSE session — so reopening a chat later still renders a
clickable plan card. The `Plan` object itself remains in the in-memory
registry (same eviction/`404` behavior `_pending()` already has today, see
[organize.py:73](../../omnifile/apps/api/routes/organize.py)); if the backend
restarted since the plan was proposed, clicking Apply on an old card gets
the existing "run the analysis again" error, not a crash. That's an accepted
limitation carried over unchanged from how Organize already behaves.

---

## 6. Provider/capability handling

`OpenAICompatibleClient` wraps the `openai` SDK against both Groq and Ollama
— both already speak OpenAI-compatible tool calling underneath, so adding
`tools=` to the `chat.completions.create(...)` call is not new plumbing.
What's real: not every configured model handles function-calling reliably
(many small local Ollama models don't). `LLMCapabilities.supports_tools`
needs to reflect the *actual configured model*, not a hardcoded constant.

**Fallback when `supports_tools` is `False`:** the agent degrades to the
current always-search behavior for that model, rather than either silently
never searching or hard-failing chat. This keeps today's behavior available
as the floor for any model that can't do better, instead of a regression for
users on constrained local models.

---

## 7. Streaming / SSE protocol

**Implemented.** `POST /ask` now emits `tool_call`/`tool_result` frames
*genuinely live*, as the agent↔tools loop actually runs — not synthesized
after the turn finishes. This is why `ChatAgent.stream()` drives LangGraph's
own `graph.stream(..., stream_mode="values")` rather than `graph.invoke()`:
each step's full state is inspected for new `tool_events` entries
(`ChatState.tool_events`, written by `chat_nodes.agent`/`chat_nodes.tools`)
and turned into a `ChatStreamEvent` immediately, before the model has
produced any answer text at all. Only the final answer's `delta` frames are
still not real incremental provider tokens (`LLMClient.stream()` has no
`tools` parameter — see §3 of the interfaces doc) — everything before that
is real, live progress, which is what lets the UI show "Searching your
documents…" the way Claude Code shows a tool invocation before its result.

The Ask UI renders this as `ToolActivityRow` (`apps/ui/src/features/ask/
components/`) — one row per tool call, spinner + a plain-language verb while
running, replaced by a short outcome (never the raw passages/plan text) once
resolved. `ChatAnswer.pending_action`/the "pending plan" card UI is still the
one remaining piece not wired up (see this doc's top-of-file status note).

**Observed live, worth flagging:** with the default Groq model
(`openai/gpt-oss-20b`) and `GenerationConfig.max_tokens`'s default (1024),
the model frequently returns an empty completion with *no* `tool_calls` and
*no* text at all, which the chat agent correctly reports as zero tool
activity and falls back to "I wasn't able to finish that within the allowed
number of steps." This has the shape of the exact reasoning-token-budget
problem `docs/CHANGELOG.md`'s "Organization hardened" entry already
diagnosed and fixed for `propose_scheme` (a reasoning model's chain-of-
thought consuming the whole output budget before emitting anything) — Ask's
chat agent shares `GenerationConfig.max_tokens` with ordinary answering and
has no equivalent per-call output-budget override the way Organization's
`ProviderLimits` gives it one. Confirmed live, not fixed here — this UI
change faithfully renders what the agent reports either way (verified
correct rendering separately, via the mock fixture — see the interfaces
doc's testing section); tuning the model/budget so tool calls actually land
is a follow-up, not a UI concern.

---

## 8. Both backends

Both desktop and cloud get `search` as a tool — `ChatStore` is already one
Postgres implementation shared unmodified by both (no tenant column; the
database connection is the isolation boundary), so persisting a pending
action needs no backend-specific handling. `propose_organization` stays
**desktop-only**: cloud has no local filesystem, and its existing
`apps/api_cloud/routes/organize.py` already only offers analysis, never
apply. The chat agent's tool registry is built per-backend — cloud's build
simply omits the organization tool, the same way its `/organize` route
already omits the apply/undo endpoints.

---

## 9. Safety model (restated for this feature specifically)

1. **No tool the model can call moves or deletes anything.** `search` is
   read-only by construction. `propose_organization` calls `plan()`, which
   is read-only by construction (it's the same call the existing "Organize"
   button makes, unchanged).
2. **Applying a plan is never reachable from the tool-calling loop.** It is
   a separate REST call triggered by an explicit UI click, exactly as it is
   today for the Library-initiated flow. A chat-originated plan is not a new
   mutation path — it's a second front door onto the one that already
   exists.
3. **Grounding enforcement is not weakened, only scoped.** A turn that calls
   `search` still cannot produce an uncited claim past validation; a turn
   that doesn't call `search` is not a RAG answer and isn't asked to justify
   citations it was never given evidence for.
4. **A model with no tool support degrades to today's behavior**, not to
   silence or failure.
5. **Bounded tool-call loop** — a runaway agent↔tools cycle cannot run
   forever within one turn.

---

## 10. Implementation roadmap (phased)

| Phase | Deliverable | Depends on |
|---|---|---|
| **0** | Wire format: `Role.TOOL`, `ToolCall`/`ToolResult`, `ToolDefinition`; `LLMClient.generate()` gains `tools=`; `OpenAICompatibleClient` sends/parses tool calls; `supports_tools` reflects real config | — |
| **1** | `search_tool.py` — extract `AnswerService`'s RAG internals into a callable tool; grounding validation reworked to be scoped/conditional | 0 |
| **2** | `propose_organization_tool.py` — thin wrapper over `IOrganizationAgent.plan()`; promote `_plans` registry to something shared between the route and the tool | 0 |
| **3** | `chat_graph.py` + `chat_agent.py` — assemble the LangGraph agent↔tools loop, bounded, over both tools | 1, 2 |
| **4** | `ChatStore` gains pending-action persistence (additive column/table, `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`) | 3 |
| **5** | `POST /ask` rewired to the chat agent; new SSE event types; frontend renders tool-activity + plan cards from chat | 3, 4 |
| **6** | Cloud parity: `apps/api_cloud` wires the same chat agent minus the organize tool | 5 |

Each phase is independently testable — 0–2 need no LangGraph and no live
LLM (fake `LLMClient` returning canned `ToolCall`s), matching how
Organization's own phases were built.

---

## 11. Risks and open questions

- **Provider tool-calling reliability varies.** Groq's `openai/gpt-oss-120b`
  needs to be verified live for tool-call fidelity the way Organization's
  JSON-parsing needed the stray-brace fix — plan for a parsing/repair path
  similar to `propose_scheme`'s, not an assumption of clean output.
- **Loop budget tuning.** Too low truncates legitimate multi-step reasoning
  (search, then propose_organization, then answer); too high risks cost/
  latency runaway on a confused model. Needs the same kind of measured
  threshold-finding Organization's batching/retry work did.
- **`_plans` registry promotion (§5)** touches `apps/api/routes/organize.py`,
  currently module-scoped state — needs a decision on where it lives once
  two callers (the route and the tool) need it (see interfaces doc §8).
- **Cost/latency of an extra LLM round trip.** Every tool-calling turn is at
  minimum two LLM calls (decide → synthesize) versus today's one. Worth
  measuring before committing to it as the default for every message,
  including trivial ones — a `hello` still costs one LLM call to decide "no
  tool needed," just no retrieval.
