"""OrganizationAgent: drives the LangGraph workflow behind IOrganizationAgent.

plan() runs the graph to the human-approval interrupt and returns the Plan.
execute() resumes the SAME graph thread with the human's decision. The interrupt
between them is the un-skippable approval gate (design §5).
"""
from __future__ import annotations

import logging
import os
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

    def plan(
        self, folder: Path, goal: str | None = None, recursive: bool | None = None
    ) -> Plan:
        thread_id = uuid4().hex
        config = {"configurable": {"thread_id": thread_id}}
        # None (not False) is the "unspecified" signal, so the node falls through
        # to AgentConfig.recursive. A plain False default here would have made
        # the config value unreachable from every caller that omits the argument
        # -- which is how recursion ended up dead in the previous version.
        initial = {"folder_path": str(folder), "goal": goal}
        if recursive is not None:
            initial["recursive"] = recursive
        self._graph.invoke(
            initial, config=config
        )  # runs scan -> ... -> plan_moves and pauses at human_approval
        values = self._graph.get_state(config).values
        return Plan(
            folder=Path(folder),
            goal=goal,
            profiles=values.get("file_profiles", []),
            scheme=values.get("scheme", []),
            moves=values.get("moves", []),
            review=values.get("review", []),
            warnings=values.get("warnings", []),
            metrics=values.get("llm_metrics", {}),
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
        performed = [m for m in moves if m.status == "done"]
        run_id = uuid4().hex
        if self._deps.history is not None and performed:
            try:
                self._deps.history.record_run(
                    run_id, str(plan.folder), performed
                )
            except Exception:  # noqa: BLE001 - the files already moved successfully
                logger.warning(
                    "Could not record organization history; undo will be "
                    "in-process only for this run.", exc_info=True,
                )
        return ExecutionReport(
            run_id=run_id,
            moved=performed,
            skipped=[m for m in moves if m.status == "skipped"],
            failed=[m for m in moves if m.status == "failed"],
            undo_journal=values.get("undo_journal", []),
            summary="; ".join(values.get("execution_log", [])) or "No changes made.",
        )

    def undo(self, report: ExecutionReport) -> ExecutionReport:
        """Replay the (already-reversed) journal to restore the original layout.

        Falls back to the persisted history when the in-process journal is
        empty, which is what makes a run undoable after a restart: the moves
        really happened, so losing the ability to reverse them because the
        backend was restarted would be a data-loss-shaped bug even though
        nothing was deleted.
        """
        journal = report.undo_journal
        if not journal and report.run_id and self._deps.history is not None:
            # Recorded forward (old -> new); undo replays them reversed.
            journal = [
                Move(src=m.dst, dst=m.src, reason="undo", job_id=m.job_id,
                     category=m.category, confidence=m.confidence)
                for m in self._deps.history.get_run(report.run_id)
            ]

        restored: list[Move] = []
        failed: list[Move] = []
        for move in journal:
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
        # empty, so "undo" would hand back the files but not the layout.
        #
        # EVERY level created has to be considered, not just the file's own
        # folder. The taxonomy is nested ("HR/Employee Records"), so undoing a
        # move into it emptied two directories; clearing only the immediate
        # parent left "HR" behind, and undo silently stopped restoring the
        # original layout the moment the taxonomy gained a second level.
        #
        # Bounded by the common ancestor of where the file went and where it
        # came from: that is exactly the subtree organization created, so the
        # walk can never climb into folders that existed beforehand.
        # remove_empty_dir still declines anything holding a file -- including
        # one the user put there after the move -- and deepest-first ordering
        # means a child is gone before its parent is tried.
        candidates: set[Path] = set()
        for move in journal:
            try:
                boundary = Path(os.path.commonpath([str(move.src), str(move.dst)]))
            except ValueError:  # different drives -- no shared ancestor to bound the walk
                candidates.add(move.src.parent)
                continue
            directory = move.src.parent
            while directory != boundary and boundary in directory.parents:
                candidates.add(directory)
                directory = directory.parent

        for directory in sorted(candidates, key=lambda p: len(p.parts), reverse=True):
            try:
                self._deps.file_ops.remove_empty_dir(directory)
            except Exception:  # noqa: BLE001 - tidying must never fail an undo
                logger.warning("Could not remove empty folder %s", directory, exc_info=True)

        # Marked undone only after the replay, and regardless of individual
        # failures: the run has been reversed as far as it can be, and offering
        # to reverse it again would re-move whatever did succeed.
        if report.run_id and self._deps.history is not None:
            try:
                self._deps.history.mark_undone(report.run_id)
            except Exception:  # noqa: BLE001 - the files are already back
                logger.warning("Could not mark run %s undone.", report.run_id, exc_info=True)

        return ExecutionReport(
            run_id=report.run_id,
            moved=restored, failed=failed,
            summary=f"Undo: {len(restored)} restored, {len(failed)} failed.",
        )
