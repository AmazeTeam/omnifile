"""Assemble the organization workflow as a LangGraph StateGraph.

Wires the seven nodes and the conditional routing around the human-approval
interrupt (design §3.2). Compiled with a checkpointer so the interrupt can pause
and later resume the run.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from langgraph.graph import END, StateGraph

from omnifile.modules.agentic.application import nodes
from omnifile.modules.agentic.domain.state import OrganizationState

if TYPE_CHECKING:
    from omnifile.modules.agentic.application.deps import AgentDeps


def _route_on_decision(state: OrganizationState) -> str:
    """Branch on the human's verdict at the approval gate."""
    status = (state.get("approval") or {}).get("status", "rejected")
    if status == "approved":
        return "approved"
    if status == "edit":
        return "edit"
    return "rejected"


def build_graph(deps: "AgentDeps", checkpointer):
    """Build and compile the organization graph over ``deps``."""
    g = StateGraph(OrganizationState)
    g.add_node("scan_folder", nodes.scan_folder(deps))
    g.add_node("profile_files", nodes.profile_files(deps))
    g.add_node("propose_scheme", nodes.propose_scheme(deps))
    g.add_node("plan_moves", nodes.plan_moves(deps))
    g.add_node("human_approval", nodes.human_approval(deps))
    g.add_node("execute_moves", nodes.execute_moves(deps))
    g.add_node("summarize", nodes.summarize(deps))

    g.set_entry_point("scan_folder")
    g.add_edge("scan_folder", "profile_files")
    g.add_edge("profile_files", "propose_scheme")
    g.add_edge("propose_scheme", "plan_moves")
    g.add_edge("plan_moves", "human_approval")
    g.add_conditional_edges("human_approval", _route_on_decision, {
        "approved": "execute_moves",
        "edit": "propose_scheme",
        "rejected": "summarize",
    })
    g.add_edge("execute_moves", "summarize")
    g.add_edge("summarize", END)

    # Deliberately no draw_mermaid_png() here. It was debug scaffolding that
    # ran on every build_graph() call -- i.e. on every OrganizationAgent
    # construction, including every test. langgraph's draw_mermaid_png()
    # defaults to MermaidDrawMethod.API, which POSTs the graph structure to
    # the third-party mermaid.ink service: an outbound network call (slow,
    # fails offline, flaky in CI) that also discloses the internal workflow
    # shape externally, plus an unconditional file write and a print() from
    # library code. The rendered diagram is committed at assets/workflow.png;
    # regenerate it deliberately from a script if the graph changes.
    return g.compile(checkpointer=checkpointer)
