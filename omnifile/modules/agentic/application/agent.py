"""OrganizationAgent: drives the LangGraph workflow behind IOrganizationAgent.

plan() runs the graph to the human-approval interrupt and returns the Plan.
execute() resumes the SAME graph thread with the human's decision. The interrupt
between them is the un-skippable approval gate (design §5).
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

from langgraph.types import Command

from omnifile.modules.agentic.application.organization_graph import build_graph
from omnifile.modules.agentic.contracts.organization_agent import IOrganizationAgent
from omnifile.modules.agentic.domain.entities import (
    ApprovalDecision,
    ExecutionReport,
    Move,
    Plan,
)

if TYPE_CHECKING:
    from omnifile.modules.agentic.application.deps import AgentDeps

logger = logging.getLogger(__name__)


class OrganizationAgent(IOrganizationAgent):
    """Concrete agent: a compiled graph + a checkpointer for pause/resume."""

    def __init__(self, deps: "AgentDeps", checkpointer) -> None:
        self._deps = deps
        self._checkpointer = checkpointer
        self._graph = build_graph(deps, checkpointer)

    def plan(self, folder: Path, goal: str | None = None, recursive: bool = False) -> Plan:
        thread_id = uuid4().hex
        config = {"configurable": {"thread_id": thread_id}}
        self._graph.invoke(
            {"folder_path": str(folder), "goal": goal, "recursive": recursive},
            config=config,
        )  # runs scan -> ... -> plan_moves and pauses at human_approval
        values = self._graph.get_state(config).values
        return Plan(
            folder=Path(folder),
            goal=goal,
            profiles=values.get("file_profiles", []),
            scheme=values.get("scheme", []),
            moves=values.get("moves", []),
            warnings=values.get("warnings", []),
            thread_id=thread_id,
        )

    def execute(self, plan: Plan, decision: ApprovalDecision) -> ExecutionReport:
        if not plan.thread_id:
            raise ValueError("Plan has no thread_id; call plan() first.")
        config = {"configurable": {"thread_id": plan.thread_id}}
        self._graph.invoke(
            Command(resume={"status": decision.status, "feedback": decision.feedback}),
            config=config,
        )
        snapshot = self._graph.get_state(config)
        values = snapshot.values

        # An "edit" loops back and pauses again at approval: nothing executed.
        if snapshot.next:
            return ExecutionReport(
                summary="Re-proposed after edit — review the new plan and approve.",
            )

        moves = values.get("moves", [])
        return ExecutionReport(
            moved=[m for m in moves if m.status == "done"],
            skipped=[m for m in moves if m.status == "skipped"],
            failed=[m for m in moves if m.status == "failed"],
            undo_journal=values.get("undo_journal", []),
            summary="; ".join(values.get("execution_log", [])) or "No changes made.",
        )

    def undo(self, report: ExecutionReport) -> ExecutionReport:
        """Replay the (already-reversed) journal to restore the original layout."""
        restored: list[Move] = []
        failed: list[Move] = []
        for move in report.undo_journal:
            try:
                self._deps.file_ops.ensure_dir(move.dst.parent)
                self._deps.file_ops.move(move.src, move.dst)
                move.status = "done"
                if self._deps.metadata_db is not None and move.job_id:
                    try:  # revert metadata.path to the restored location; best-effort
                        self._deps.metadata_db.update_path(move.job_id, str(move.dst))
                    except Exception:  # noqa: BLE001
                        logger.warning("Undo path sync failed for %s", move.job_id, exc_info=True)
                restored.append(move)
            except Exception as exc:  # noqa: BLE001 - undo is best-effort too
                move.status = "failed"
                move.error = f"{type(exc).__name__}: {exc}"
                failed.append(move)
                logger.warning("Undo move failed: %s -> %s (%s)", move.src, move.dst, exc)

        # Restoring the files leaves the folders execution created standing
        # empty, so "undo" would hand back the files but not the layout. Only
        # folders the moves emptied are considered, and remove_empty_dir
        # declines anything still holding a file -- including one the user put
        # there after the move. Deepest first, so a nested folder is gone
        # before its parent is tried.
        candidates = {move.src.parent for move in report.undo_journal}
        for directory in sorted(candidates, key=lambda p: len(p.parts), reverse=True):
            try:
                self._deps.file_ops.remove_empty_dir(directory)
            except Exception:  # noqa: BLE001 - tidying must never fail an undo
                logger.warning("Could not remove empty folder %s", directory, exc_info=True)

        return ExecutionReport(
            moved=restored, failed=failed,
            summary=f"Undo: {len(restored)} restored, {len(failed)} failed.",
        )
