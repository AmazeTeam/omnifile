"""Chat agent node implementations: agent (LLM call) and tools (dispatch)."""
from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from omnifile.modules.agentic.domain.chat_state import ChatState
from omnifile.modules.agentic.domain.citation_pool import remap_markers
from omnifile.modules.shared.schemas import Message, Role, TextContent, ToolCall

if TYPE_CHECKING:
    from omnifile.modules.agentic.application.chat_deps import ChatAgentDeps


def route_entry(state: "ChatState") -> str:
    """Decides where a turn STARTS -- see chat_graph.py's conditional edges
    out of START. `force_search` is set once, at graph-build time
    (ChatAgent._initial_state), whenever the user attached scoped content:
    detour through forced_search before the model gets a say, rather than
    trusting it to notice the attachment matters (see forced_search's own
    docstring for why)."""
    return "forced_search" if state.get("force_search") else "agent"


def _last_user_text(messages: list[Message]) -> str:
    """The current turn's question, for the tool call forced_search
    synthesizes. `_initial_state` always appends the USER message last, but
    this walks from the end rather than indexing [-1] blindly."""
    for message in reversed(messages):
        if message.role == Role.USER and message.content:
            return message.content[0].text
    return ""


def agent(deps: "ChatAgentDeps"):
    def _node(state: "ChatState") -> dict:
        # Never offer tools to a model the config itself says can't be
        # trusted to use them (GenerationConfig.supports_tools, False for
        # for_ollama()'s preset -- "many small local Ollama models [handle
        # function-calling] not well", per that field's own docstring).
        # Dangling tool definitions in front of one anyway is exactly how a
        # weak model free-associates a plausible-sounding "I couldn't find
        # anything" instead of actually calling search -- found live.
        # ChatAgent.force_search (chat_agent.py) already guarantees the
        # FIRST search happens regardless via forced_search; this just keeps
        # every later round consistent with that same floor rather than
        # re-tempting the model into unreliable tool-calling on round 2+.
        offer_tools = bool(deps.tool_registry) and deps.llm_client.capabilities.supports_tools
        definitions = deps.tool_registry.definitions() if offer_tools else None
        answer = deps.llm_client.generate(state["messages"], tools=definitions)

        content = [TextContent(text=answer.text)] if answer.text else []
        assistant_message = Message(
            role=Role.ASSISTANT, content=content,
            tool_calls=answer.tool_calls or None,
        )
        rounds_remaining = state.get("rounds_remaining", 1) - 1

        # No tool calls -> this turn is over. A forced stop (budget exhausted
        # while the model still wanted a tool) still ends the turn, but with
        # whatever text the model gave alongside the request, which is often
        # empty -- the driver (ChatAgent) supplies a fallback for that case
        # rather than the graph inventing user-facing copy.
        is_final = not answer.tool_calls or rounds_remaining <= 0

        tool_events = list(state.get("tool_events", []))
        for call in answer.tool_calls or []:
            tool_events.append(
                {"kind": "call", "callId": call.id, "name": call.name, "arguments": call.arguments}
            )

        return {
            "messages": state["messages"] + [assistant_message],
            "rounds_remaining": rounds_remaining,
            "final_text": answer.text if is_final else None,
            "tool_events": tool_events,
        }

    return _node


def tools(deps: "ChatAgentDeps"):
    def _node(state: "ChatState") -> dict:
        last = state["messages"][-1]
        calls = last.tool_calls or []

        messages = list(state["messages"])
        pool = dict(state.get("citation_pool", {}))
        next_marker = state.get("next_marker", 1)
        warnings = list(state.get("warnings", []))
        conflicts = list(state.get("conflicts", []))
        pending_action = state.get("pending_action")
        tool_events = list(state.get("tool_events", []))

        for call in calls:
            tool = deps.tool_registry.get(call.name)
            if tool is None:
                result_text = f"Unknown tool: {call.name}"
                payload = None
            else:
                try:
                    result = tool.run(**call.arguments)
                except Exception as exc:  # noqa: BLE001 - one bad call must not crash the turn
                    result_text = f"Tool '{call.name}' failed: {exc}"
                    payload = None
                else:
                    result_text = result.content
                    payload = result.payload

            if payload and payload.get("kind") == "organization_plan":
                pending_action = payload

            if payload and "sources" in payload:
                mapping: dict[str, str] = {}
                for local_marker, source in payload["sources"].items():
                    global_marker = str(next_marker)
                    mapping[local_marker] = global_marker
                    pool[global_marker] = {**source, "marker": global_marker}
                    next_marker += 1
                result_text = remap_markers(result_text, mapping)
                for conflict in payload.get("conflicts", []):
                    conflicts.append(
                        replace(
                            conflict,
                            markers=tuple(mapping.get(m, m) for m in conflict.markers),
                        )
                    )
                warnings.extend(payload.get("injection_warnings", []))

            messages.append(
                Message(
                    role=Role.TOOL, content=[TextContent(text=result_text)],
                    tool_call_id=call.id,
                )
            )
            tool_events.append({
                "kind": "result", "callId": call.id, "name": call.name,
                "summary": _summarize_result(payload, result_text),
            })

        return {
            "messages": messages,
            "citation_pool": pool,
            "next_marker": next_marker,
            "conflicts": conflicts,
            "warnings": warnings,
            "pending_action": pending_action,
            "tool_events": tool_events,
        }

    return _node


def forced_search(deps: "ChatAgentDeps"):
    """Runs BEFORE the model gets a first turn, whenever route_entry sends
    execution here (scope_job_ids is not None -- see ChatState.force_search).

    Restores a guarantee the old RagAnswerer-direct /ask path had for free
    (retrieve() ran unconditionally every turn, see rag_answerer.py's
    _prepare) and the tool-calling graph does not: CHAT_SYSTEM_PROMPT tells
    the model to "answer directly... for anything you already know" with no
    mention of an attached scope at all, so a self-referential or off-topic
    question against a real attachment could otherwise be answered straight
    from the model's own knowledge, never touching what the user actually
    scoped to (found live: an attached image, asked "tell me about
    omnifile", answered with a generic description of the app itself).

    Synthesizes exactly one ToolCall for "search" -- as if the model had
    already requested it -- and delegates the actual dispatch to the
    existing tools() node rather than duplicating its dispatch/marker-
    remapping/citation-pool logic. If that search finds nothing (empty
    citation_pool -- SearchTool's own established "found nothing" signal,
    see search_tool.py's refusal branch), the turn ends right here with the
    tool's own refusal text as the final answer -- no LLM call spent on a
    question a real search already proved the scope can't answer, mirroring
    old RagAnswerer.answer()'s `if prep.refusal: return prep.refusal`. If it
    finds something, the graph continues into agent normally with that
    context already in history; the model can still call search again for
    follow-ups (filters, a refined query) -- only the FIRST look is forced.
    """
    tools_node = tools(deps)

    def _node(state: "ChatState") -> dict:
        question = _last_user_text(state["messages"])
        call = ToolCall(id="forced_search", name="search", arguments={"query": question})
        synthetic = Message(role=Role.ASSISTANT, content=[], tool_calls=[call])

        tool_events = list(state.get("tool_events", []))
        tool_events.append(
            {"kind": "call", "callId": call.id, "name": call.name, "arguments": call.arguments}
        )

        seeded: "ChatState" = {
            **state,
            "messages": state["messages"] + [synthetic],
            "tool_events": tool_events,
        }
        result = tools_node(seeded)

        if not result["citation_pool"]:
            refusal_text = result["messages"][-1].content[0].text
            return {**result, "final_text": refusal_text}
        return result

    return _node


def route_after_forced_search(state: "ChatState") -> str:
    # Mirrors route_after_agent's own "read the decision back" shape --
    # forced_search sets final_text itself exactly when it already decided
    # the turn is over (nothing found in scope), same convention agent()
    # uses for its own is_final decision.
    return "done" if state.get("final_text") is not None else "agent"


def _summarize_result(payload: dict | None, result_text: str) -> str:
    """A short, UI-sized outcome for one tool call -- never the raw passage/
    plan text, which can be arbitrarily long. Shape-driven off ``payload``
    (set by the tool itself), not the tool's name, so a new tool's result is
    summarized reasonably without a new branch here as long as its payload
    follows one of the two existing shapes (search_tool.py's ``sources``,
    propose_organization_tool.py's ``kind: "organization_plan"``)."""
    if payload is None:
        # No payload -- either an unknown tool or the tool itself declined to
        # run (e.g. search_tool.py's own "Invalid filter" message). result_text
        # is already a short, human-readable explanation in that case.
        return result_text[:200]
    if "sources" in payload:
        count = len(payload["sources"])
        return f"Found {count} result{'' if count == 1 else 's'}" if count else "No results found"
    if payload.get("kind") == "organization_plan":
        count = len(payload.get("folders", []))
        return f"Proposed {count} folder{'' if count == 1 else 's'}"
    return result_text[:200]


def route_after_agent(state: "ChatState") -> str:
    # The agent node already decides "is this final" (no tool_calls, or the
    # round budget ran out) and sets final_text accordingly -- routing just
    # reads that decision back rather than re-deriving it.
    return "done" if state.get("final_text") is not None else "call_tools"
