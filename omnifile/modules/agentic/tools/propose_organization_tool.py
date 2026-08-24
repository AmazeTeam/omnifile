"""ProposeOrganizationTool: the chat agent's only path into Organization.

Wraps ``IOrganizationAgent.plan()`` -- scan, profile, propose, plan moves --
which is read-only and moves nothing (see organization_agent_plan.md §5).
There is deliberately no matching "apply" tool: an LLM deciding, from chat
text, that the user meant "yes, go ahead" is not the approval gate this
codebase has hardened repeatedly (docs/agentic/chat_agent_plan.md §2.3).
Applying a plan stays exactly what it already is -- ``POST
/organize/apply``, triggered by an explicit UI click on the plan this tool
hands back (identified by ``planId``) -- entirely outside the tool-calling
loop. This tool's only job is to produce that ``planId`` and describe the
plan in a form the chat model can relay to the user.

The plan is registered into the SAME ``PlanRegistry`` the ``/organize``
route already uses (see plan_registry.py), so a plan proposed from chat is
applicable through the existing endpoint without any new mutation path.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable
from uuid import uuid4

from omnifile.modules.agentic.contracts.tool import ITool
from omnifile.modules.shared.schemas import ToolDefinition, ToolResult

if TYPE_CHECKING:
    from omnifile.modules.agentic.application.plan_registry import PlanRegistry
    from omnifile.modules.agentic.contracts.organization_agent import IOrganizationAgent
    from omnifile.modules.agentic.domain.entities import Plan

_DEFINITION = ToolDefinition(
    name="propose_organization",
    description=(
        "Analyze a folder and propose how to organize it into subfolders. "
        "Read-only -- this only plans, it never moves or deletes anything. "
        "Use it when the user asks what's in a folder, whether it needs "
        "organizing, or asks you to organize it. Actually moving the files "
        "always requires the user's own explicit click on the plan this "
        "returns -- you cannot apply it yourself, so never claim you have "
        "moved anything; describe the proposal and tell them to review and "
        "apply it."
    ),
    parameters={
        "type": "object",
        "properties": {
            "folder": {
                "type": "string",
                "description": "Absolute path of the folder to analyze.",
            },
            "recursive": {
                "type": "boolean",
                "description": "Whether to also look inside subfolders. Omit to use the default.",
            },
        },
        "required": ["folder"],
    },
)


class ProposeOrganizationTool(ITool):
    name = "propose_organization"
    description = _DEFINITION.description

    def __init__(
        self,
        agent_factory: "Callable[[], IOrganizationAgent]",
        plan_registry: "PlanRegistry",
    ) -> None:
        """``agent_factory`` builds a fresh IOrganizationAgent per call --
        mirroring apps/api/routes/organize.py's analyze_organization, which
        builds one per analysis rather than reusing a startup singleton,
        since each plan() compiles its own LangGraph thread and pauses it at
        the (separate, organization-graph-owned) human-approval interrupt."""
        self._agent_factory = agent_factory
        self._plan_registry = plan_registry

    def definition(self) -> ToolDefinition:
        return _DEFINITION

    def run(
        self, folder: str = "", recursive: bool | None = None, **_ignored: Any
    ) -> ToolResult:
        from pathlib import Path

        target = Path(folder)
        if not target.exists() or not target.is_dir():
            return ToolResult(
                call_id="", name=self.name,
                content=f"'{folder}' is not a folder that exists. Ask the user for the correct path.",
                payload=None,
            )

        agent = self._agent_factory()
        plan = agent.plan(target, recursive=recursive)
        plan_id = uuid4().hex
        self._plan_registry.remember(plan_id, agent, plan)

        return ToolResult(
            call_id="", name=self.name,
            content=_summarize(plan),
            payload={
                "kind": "organization_plan",
                "planId": plan_id,
                "folder": str(target),
                "folders": [
                    {
                        "name": f.name,
                        "rationale": f.rationale,
                        "confidence": f.confidence,
                        "fileCount": len(f.file_paths),
                    }
                    for f in plan.scheme
                ],
                "movesCount": len(plan.moves),
                "reviewCount": len(plan.review),
                "warnings": plan.warnings,
            },
        )


def _summarize(plan: "Plan") -> str:
    if not plan.scheme:
        return (
            f"No organization was proposed for this folder ({len(plan.profiles)} "
            "file(s) scanned) -- it may already be well-organized, or there was "
            "nothing to group. Nothing needs review."
        )
    lines = [
        f"Proposed {len(plan.scheme)} folder(s) for {plan.folder} "
        f"({len(plan.moves)} file(s) to move, {len(plan.review)} left for review):"
    ]
    for folder in plan.scheme:
        lines.append(f"- {folder.name} ({len(folder.file_paths)} file(s)): {folder.rationale}")
    if plan.warnings:
        lines.append("Warnings: " + "; ".join(plan.warnings))
    lines.append(
        "This is a proposal only -- nothing has moved. The user must review and "
        "click apply in the app themselves; you cannot do it for them."
    )
    return "\n".join(lines)
