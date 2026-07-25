"""Assemble the organization workflow as a LangGraph StateGraph.

Wires the seven nodes and the conditional routing around the human-approval
interrupt (design §3.2). Compiled with a checkpointer so the interrupt can pause
and later resume the run.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from pathlib import Path
from IPython.display import Image, display
import os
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
    #save the workflow image as png
    app = g.compile(checkpointer=checkpointer)

    # Save workflow image
    output_dir = Path("assets")
    output_dir.mkdir(parents=True, exist_ok=True)

    png_data = app.get_graph().draw_mermaid_png()

    with open(output_dir / "workflow.png", "wb") as f:
        f.write(png_data)

    print("Workflow saved to assets/workflow.png")

    return app
