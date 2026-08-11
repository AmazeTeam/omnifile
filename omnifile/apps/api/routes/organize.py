"""POST /organize -- semantic clustering for Library's Organization view,
plus the approve/execute/undo steps that actually apply it.

``/organize`` runs the LangGraph organization agent's plan() step (scan ->
profile -> propose_scheme -> plan_moves) and returns the proposed scheme. It
moves nothing: plan() pauses at the agent's human-approval interrupt, which is
the un-skippable gate in modules/agentic/contracts/organization_agent.py.

``/organize/apply`` resumes that same paused graph with an "approved" decision
and performs the moves; ``/organize/undo`` reverses them from the execution
journal. Both are desktop-only -- they move files on a local filesystem, which
cloud tenants do not have. Cloud's apps/api_cloud/routes/organize.py stays
plan-only and keeps sharing the response shape in api_shared/wire.py.

The agent instance is held between plan and apply on purpose: execute() must
resume the *same* LangGraph thread the plan paused on, and the checkpointer
that thread lives in is a MemorySaver owned by that agent (see
modules/agentic/application/factory.py). Rebuilding the agent would lose the
thread and there would be nothing to approve.
"""
from __future__ import annotations

import logging
from collections import OrderedDict
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from omnifile.apps.api.dependencies import get_worker_config
from omnifile.apps.api_shared.concurrency import ORGANIZE_LIMITER
from omnifile.apps.api_shared.wire import OrganizeResponse

if TYPE_CHECKING:
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.agentic.contracts.organization_agent import IOrganizationAgent
    from omnifile.modules.agentic.domain.entities import ExecutionReport, Plan

logger = logging.getLogger(__name__)

router = APIRouter()

# How many analysed-but-not-yet-applied plans to keep. Each holds the agent
# and its profiles, so this is bounded rather than left to grow: a user who
# clicks "Organize Library" repeatedly without ever applying would otherwise
# pin every one of those graphs in memory for the life of the process.
_MAX_PENDING_PLANS = 8


class _PendingPlan:
    """One analysed plan, kept alive so it can be approved and then undone."""

    def __init__(self, agent: "IOrganizationAgent", plan: "Plan") -> None:
        self.agent = agent
        self.plan = plan
        self.report: "ExecutionReport | None" = None


_plans: "OrderedDict[str, _PendingPlan]" = OrderedDict()


def _remember(agent: "IOrganizationAgent", plan: "Plan") -> str:
    plan_id = uuid4().hex
    _plans[plan_id] = _PendingPlan(agent, plan)
    while len(_plans) > _MAX_PENDING_PLANS:
        _plans.popitem(last=False)
    return plan_id


def _pending(plan_id: str) -> _PendingPlan:
    entry = _plans.get(plan_id)
    if entry is None:
        # Evicted, or the API restarted since the analysis. The plan cannot be
        # reconstructed -- say so plainly instead of failing obscurely, since
        # the fix is simply to analyse again.
        raise HTTPException(
            status_code=404,
            detail="That analysis is no longer available. Run the organization analysis again.",
        )
    return entry


class OrganizeRequest(BaseModel):
    path: str


class DesktopOrganizeResponse(OrganizeResponse):
    """Desktop's ``/organize`` response: the shared clustering shape plus the
    handle needed to approve it. Cloud has no apply step and so keeps
    returning the plain shared model."""

    planId: str


class ApplyRequest(BaseModel):
    planId: str


class MoveOut(BaseModel):
    src: str
    dst: str
    reason: str
    error: str | None = None


class ApplyResponse(BaseModel):
    moved: list[MoveOut]
    skipped: list[MoveOut]
    failed: list[MoveOut]
    summary: str
    # Whether /organize/undo can still reverse this run. False once there is
    # nothing journalled to reverse (or after an undo has already run), so the
    # UI can disable the control rather than offer a no-op.
    canUndo: bool


def _moves_out(moves) -> list[MoveOut]:
    return [
        MoveOut(src=str(m.src), dst=str(m.dst), reason=m.reason, error=m.error) for m in moves
    ]


@router.post("/organize", response_model=DesktopOrganizeResponse)
def analyze_organization(
    payload: OrganizeRequest,
    request: Request,
    worker_config: "WorkerConfig" = Depends(get_worker_config),
) -> DesktopOrganizeResponse:
    folder = Path(payload.path)
    if not folder.exists() or not folder.is_dir():
        raise HTTPException(status_code=404, detail=f"Folder not found: {folder}")

    from omnifile.modules.agentic.application.factory import build_organization_agent

    # Built fresh per analysis, not a startup singleton: each plan() compiles a
    # new LangGraph thread and pauses it at the approval interrupt. The agent
    # is then held in _plans only until it is applied or evicted.
    #
    # generation_config passed explicitly: the factory otherwise constructs its
    # own GenerationConfig(), which defaults to Groq and so ignored the user's
    # provider selection entirely -- local mode still sent every filename and
    # summary to a hosted API.
    agent = build_organization_agent(
        worker_config, generation_config=request.app.state.generation_config
    )
    # plan() runs the LLM step synchronously and returns when it is done, so
    # a plain slot is enough here -- unlike Ask, nothing outlives the handler.
    with ORGANIZE_LIMITER.slot():
        plan = agent.plan(folder)
    plan_id = _remember(agent, plan)

    logger.info("Organization analysis for %s: %d cluster(s).", folder, len(plan.scheme))
    base = OrganizeResponse.from_scheme(plan.scheme, plan.warnings)
    return DesktopOrganizeResponse(folders=base.folders, warnings=base.warnings, planId=plan_id)


@router.post("/organize/apply", response_model=ApplyResponse)
def apply_organization(payload: ApplyRequest) -> ApplyResponse:
    """Approve a previously analysed plan and perform its moves."""
    entry = _pending(payload.planId)
    if entry.report is not None:
        raise HTTPException(status_code=409, detail="That plan has already been applied.")

    from omnifile.modules.agentic.domain.entities import ApprovalDecision

    report = entry.agent.execute(entry.plan, ApprovalDecision(status="approved"))
    entry.report = report

    logger.info(
        "Organization applied: %d moved, %d skipped, %d failed.",
        len(report.moved), len(report.skipped), len(report.failed),
    )
    return ApplyResponse(
        moved=_moves_out(report.moved),
        skipped=_moves_out(report.skipped),
        failed=_moves_out(report.failed),
        summary=report.summary,
        canUndo=bool(report.undo_journal),
    )


@router.post("/organize/undo", response_model=ApplyResponse)
def undo_organization(payload: ApplyRequest) -> ApplyResponse:
    """Put the files back where they were, using the execution journal."""
    entry = _pending(payload.planId)
    if entry.report is None:
        raise HTTPException(status_code=409, detail="That plan has not been applied yet.")
    if not entry.report.undo_journal:
        raise HTTPException(status_code=409, detail="There is nothing to undo for that plan.")

    report = entry.agent.undo(entry.report)
    # The journal is spent: undoing twice would move the files a second time,
    # in the same direction, which is not a second undo but a fresh mistake.
    entry.report.undo_journal = []

    logger.info("Organization undone: %d restored, %d failed.", len(report.moved), len(report.failed))
    return ApplyResponse(
        moved=_moves_out(report.moved),
        skipped=[],
        failed=_moves_out(report.failed),
        summary=report.summary,
        canUndo=False,
    )
