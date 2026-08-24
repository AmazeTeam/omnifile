"""Assemble the chat agent as a LangGraph StateGraph.

Plain ReAct-style loop: agent (LLM call, possibly with tool_calls) <-> tools
(dispatch), until the agent node produces a final answer. No interrupt() of
its own -- unlike organization_graph.py, nothing here pauses for a human.
The one interrupt that matters (Organization's own human-approval gate) stays
exactly where it already lives, one layer down, reached only through
propose_organization_tool calling IOrganizationAgent.plan() -- which runs
that graph to ITS OWN interrupt and back out, never touching this graph's
state. See docs/agentic/chat_agent_interfaces.md §6.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from langgraph.graph import END, StateGraph

from omnifile.modules.agentic.application import chat_nodes
from omnifile.modules.agentic.domain.chat_state import ChatState

if TYPE_CHECKING:
    from omnifile.modules.agentic.application.chat_deps import ChatAgentDeps


def build_chat_graph(deps: "ChatAgentDeps"):
    g = StateGraph(ChatState)
    g.add_node("agent", chat_nodes.agent(deps))
    g.add_node("tools", chat_nodes.tools(deps))

    g.set_entry_point("agent")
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
