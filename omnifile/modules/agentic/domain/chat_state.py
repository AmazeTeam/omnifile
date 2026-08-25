"""ChatState: the typed dict LangGraph threads through the chat agent's nodes.

No ``total=False`` reducer magic here either (see OrganizationState's own
note on ``warnings``) -- every node returns the FULL value for any key it
touches; LangGraph replaces, it does not merge, unless a reducer is declared.
"""
from __future__ import annotations

from typing import TypedDict

from omnifile.modules.shared.schemas import Message


class ChatState(TypedDict, total=False):
    messages: list[Message]             # full LLM-visible turn history, incl. tool round trips
    rounds_remaining: int                # agent<->tools loop budget for this turn

    # Set once at graph-build time (ChatAgent._initial_state), true when
    # EITHER scope_job_ids is not None (a real scope, or the deliberate
    # empty-list "scoped to nothing" state -- never the unscoped default) OR
    # the configured LLM doesn't support tool-calling reliably
    # (GenerationConfig.supports_tools=False, the for_ollama() preset -- see
    # docs/agentic/chat_agent_plan.md §6's promised, previously-unimplemented
    # "degrades to always-search" fallback). Read exactly once, by the
    # conditional edge out of START (chat_nodes.route_entry): the loop never
    # returns to START, so this never needs re-checking or resetting mid-turn.
    force_search: bool

    citation_pool: dict[str, dict]       # global marker -> serialized source (tools node)
    next_marker: int                     # next global marker to assign
    conflicts: list                      # Conflict objects, globally-keyed
    warnings: list[str]                  # injection warnings etc., accumulated across tool calls
    pending_action: dict | None          # e.g. {"kind": "organization_plan", "planId": ...}

    # Append-only log of {"kind": "call"|"result", "callId", "name", ...} --
    # one "call" entry per requested ToolCall (written by the agent node) and
    # one "result" entry per resolved call (written by the tools node). This
    # is how ChatAgent.stream() surfaces live tool activity to the UI: it
    # diffs this list's length against what it's already emitted as it reads
    # each LangGraph step, rather than re-deriving activity from `messages`
    # (which carries the full passage text, not a UI-sized summary).
    tool_events: list[dict]

    final_text: str | None               # set once the agent node returns no tool_calls
