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

from omnifile.apps.api.dependencies import get_generation_config, get_worker_config
from omnifile.apps.api_shared.concurrency import ORGANIZE_LIMITER
from omnifile.apps.api_shared.wire import OrganizeResponse

if TYPE_CHECKING:
    from omnifile.config.generation import GenerationConfig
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
    # None defers to AgentConfig.recursive (currently on). Explicit here so the
    # UI can offer the choice per run without the server guessing which folders
    # are worth descending into.
    recursive: bool | None = None


class ReviewOut(BaseModel):
    """A file the plan deliberately did NOT move, and why.

    Two reasons, distinguished by ``status``: ``skipped`` means it is already
    filed correctly, ``review`` means the evidence was too weak to act on. Both
    are shown, because "we looked at this and chose to leave it" and "we did not
    look at this" are very different statements to make about someone's files.
    """

    src: str
    dst: str
    reason: str
    category: str | None = None
    confidence: str = "unknown"
    status: str = "review"


class OrganizeSummaryOut(BaseModel):
    """Headline counts for the preview screen."""

    filesScanned: int
    foldersProposed: int
    moves: int
    highConfidence: int
    needsReview: int
    alreadyFiled: int
    # Run observability: LLM calls, retries, batch splits, token totals,
    # duration. Counts only -- never filenames or document content, so this is
    # safe to log. Empty when no language model ran.
    metrics: dict = {}


class DesktopOrganizeResponse(OrganizeResponse):
    """Desktop's ``/organize`` response: the shared clustering shape plus the
    handle needed to approve it. Cloud has no apply step and so keeps
    returning the plain shared model."""

    planId: str
    review: list[ReviewOut] = []
    summary: OrganizeSummaryOut


class ApplyRequest(BaseModel):
    planId: str


class MoveOut(BaseModel):
    src: str
    dst: str
    reason: str
    error: str | None = None
    category: str | None = None
    confidence: str = "high"


class ApplyResponse(BaseModel):
    moved: list[MoveOut]
    skipped: list[MoveOut]
    failed: list[MoveOut]
    summary: str
    # Whether /organize/undo can still reverse this run. False once there is
    # nothing journalled to reverse (or after an undo has already run), so the
    # UI can disable the control rather than offer a no-op.
    canUndo: bool
    # Handle for undoing this run *after a restart*, when the in-memory plan is
    # gone. Null when history could not be recorded, in which case undo is only
    # possible while this process lives.
    runId: str | None = None


class UndoRequest(BaseModel):
    """Either handle works. ``planId`` is the in-process path (fast, and the
    only one available when history is unavailable); ``runId`` is the durable
    one that still works after the backend restarted."""

    planId: str | None = None
    runId: str | None = None


def _llm_client(generation_config: "GenerationConfig", agent_config: "AgentConfig"):
    """An LLM client over the *live* config, tuned for classification.

    Two deliberate overrides of the answering config, because classification is
    a different job from answering a question:

    - ``temperature=0``. Ask is a conversation and benefits from 0.2; this is a
      routing decision that moves files, and the same corpus organised twice
      should produce the same folders. Sampling was measurably a source of
      run-to-run divergence.
    - ``max_tokens`` from the agent's provider limits. Sharing Ask's 1024 meant
      every classification reply was truncated by a reasoning model before it
      emitted any JSON, which silently degraded the entire run to grouping by
      file extension.

    Returns None when no key is configured -- a supported state, not an error:
    propose_scheme falls back to its deterministic scheme and says so.
    """
    if not generation_config.api_keys:
        return None
    from dataclasses import replace

    from omnifile.modules.generation.infrastructure.openai_compatible import (
        OpenAICompatibleClient,
    )

    return OpenAICompatibleClient(replace(
        generation_config,
        temperature=0.0,
        max_tokens=agent_config.provider_limits.max_output_tokens,
    ))


def _moves_out(moves) -> list[MoveOut]:
    return [
        MoveOut(src=str(m.src), dst=str(m.dst), reason=m.reason, error=m.error,
                category=m.category, confidence=m.confidence)
        for m in moves
    ]


@router.post("/organize", response_model=DesktopOrganizeResponse)
def analyze_organization(
    payload: OrganizeRequest,
    request: Request,
    worker_config: "WorkerConfig" = Depends(get_worker_config),
    generation_config: "GenerationConfig" = Depends(get_generation_config),
) -> DesktopOrganizeResponse:
    folder = Path(payload.path)
    if not folder.exists() or not folder.is_dir():
        raise HTTPException(status_code=404, detail=f"Folder not found: {folder}")

    from omnifile.modules.agentic.application.factory import build_organization_agent

    # Built fresh per analysis, not a startup singleton: each plan() compiles a
    # new LangGraph thread and pauses it at the approval interrupt. The agent
    # is then held in _plans only until it is applied or evicted.
    #
    # The client is built from app.state's generation_config, never from the
    # factory's GenerationConfig() default: that default is Groq, so a user on
    # local/Ollama still had every filename and summary sent to a hosted API.
    # _llm_client also pins temperature to 0 and gives classification its own
    # output budget, neither of which the answering config should carry.
    from omnifile.config.agent import AgentConfig

    agent_config = AgentConfig()
    agent = build_organization_agent(
        worker_config, agent_config,
        llm_client=_llm_client(generation_config, agent_config),
    )
    # plan() runs the LLM step synchronously and returns when it is done, so
    # a plain slot is enough here -- unlike Ask, nothing outlives the handler.
    with ORGANIZE_LIMITER.slot():
        plan = agent.plan(folder, recursive=payload.recursive)
    plan_id = _remember(agent, plan)

    logger.info(
        "Organization analysis for %s: %d category(ies), %d move(s), %d left in place. "
        "LLM: %s",
        folder, len(plan.scheme), len(plan.moves), len(plan.review), plan.metrics or "not used",
    )
    base = OrganizeResponse.from_scheme(plan.scheme, plan.warnings)
    return DesktopOrganizeResponse(
        folders=base.folders,
        warnings=base.warnings,
        planId=plan_id,
        review=[
            ReviewOut(src=str(m.src), dst=str(m.dst), reason=m.reason,
                      category=m.category, confidence=m.confidence, status=m.status)
            for m in plan.review
        ],
        summary=OrganizeSummaryOut(
            filesScanned=len(plan.profiles),
            # Counted over the flat scheme, not the tree: a synthesised parent
            # level is a rendering detail, not a folder anyone decided on.
            foldersProposed=len(plan.scheme),
            moves=len(plan.moves),
            highConfidence=sum(1 for m in plan.moves if m.confidence == "high"),
            needsReview=sum(1 for m in plan.review if m.status == "review"),
            alreadyFiled=sum(1 for m in plan.review if m.status == "skipped"),
            metrics=plan.metrics,
        ),
    )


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
        runId=report.run_id,
    )


@router.post("/organize/undo", response_model=ApplyResponse)
def undo_organization(
    payload: UndoRequest,
    worker_config: "WorkerConfig" = Depends(get_worker_config),
) -> ApplyResponse:
    """Put the files back where they were, using the execution journal."""
    from omnifile.modules.agentic.domain.entities import ExecutionReport

    if payload.planId:
        entry = _pending(payload.planId)
        if entry.report is None:
            raise HTTPException(status_code=409, detail="That plan has not been applied yet.")
        if not entry.report.undo_journal:
            raise HTTPException(
                status_code=409, detail="There is nothing to undo for that plan."
            )
        agent, report = entry.agent, entry.report
        report = agent.undo(report)
        # The journal is spent: undoing twice would move the files a second
        # time, in the same direction, which is not a second undo but a fresh
        # mistake.
        entry.report.undo_journal = []
    elif payload.runId:
        # The plan is gone (restart, or evicted) but the run was recorded. Build
        # a fresh agent purely to reuse its file_ops/metadata wiring; the moves
        # come from the database, not from any in-memory plan. Whatever LLM the
        # factory wires up is never called: undo replays a journal and
        # classifies nothing.
        from omnifile.modules.agentic.application.factory import build_organization_agent

        agent = build_organization_agent(worker_config)
        report = agent.undo(ExecutionReport(run_id=payload.runId))
        if not report.moved and not report.failed:
            raise HTTPException(
                status_code=404,
                detail="That organization run is unknown or has already been undone.",
            )
    else:
        raise HTTPException(status_code=400, detail="Provide either planId or runId.")

    logger.info("Organization undone: %d restored, %d failed.",
                len(report.moved), len(report.failed))
    return ApplyResponse(
        moved=_moves_out(report.moved),
        skipped=[],
        failed=_moves_out(report.failed),
        summary=report.summary,
        canUndo=False,
        runId=report.run_id,
    )
