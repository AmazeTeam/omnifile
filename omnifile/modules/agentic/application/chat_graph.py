"""Assemble the chat agent as a LangGraph StateGraph.

Plain ReAct-style loop: agent (LLM call, possibly with tool_calls) <-> tools
(dispatch), until the agent node produces a final answer -- except entry is
conditional, not fixed: a turn scoped to attached content detours through
forced_search first (ChatState.force_search, set by ChatAgent whenever
scope_job_ids is not None), so the model is never free to skip consulting
it. See chat_nodes.forced_search's own docstring for why that guarantee
can't be left to the system prompt alone. No interrupt() of
its own -- unlike organization_graph.py, nothing here pauses for a human.
The one interrupt that matters (Organization's own human-approval gate) stays
exactly where it already lives, one layer down, reached only through
propose_organization_tool calling IOrganizationAgent.plan() -- which runs
that graph to ITS OWN interrupt and back out, never touching this graph's
state. See docs/agentic/chat_agent_interfaces.md §6.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from langgraph.graph import END, START, StateGraph

from omnifile.modules.agentic.application import chat_nodes
from omnifile.modules.agentic.domain.chat_state import ChatState

if TYPE_CHECKING:
    from omnifile.modules.agentic.application.chat_deps import ChatAgentDeps


def build_chat_graph(deps: "ChatAgentDeps"):
    g = StateGraph(ChatState)
    g.add_node("forced_search", chat_nodes.forced_search(deps))
    g.add_node("agent", chat_nodes.agent(deps))
    g.add_node("tools", chat_nodes.tools(deps))

    # Conditional entry, not set_entry_point("agent"): a turn scoped to
    # attached content (ChatState.force_search) detours through
    # forced_search first, so the model never gets a chance to skip
    # consulting it -- see forced_search's own docstring. An unscoped turn
    # routes straight to "agent", identical to the old fixed entry point.
    g.add_conditional_edges(START, chat_nodes.route_entry, {
        "forced_search": "forced_search",
        "agent": "agent",
    })
    g.add_conditional_edges("forced_search", chat_nodes.route_after_forced_search, {
        "agent": "agent",
        "done": END,
    })
    g.add_conditional_edges("agent", chat_nodes.route_after_agent, {
        "call_tools": "tools",
        "done": END,
    })
    g.add_edge("tools", "agent")

    # No checkpointer: a chat turn runs start to finish in one call, unlike
    # Organization's plan()/execute() split. Persisting across turns is
    # ChatStore's job (history is replayed into `messages` at the start of
    # the next turn), not this graph's.
    return g.compile()
