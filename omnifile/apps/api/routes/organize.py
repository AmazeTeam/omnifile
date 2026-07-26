"""POST /organize -- read-only semantic clustering for Library's Organization view.

Runs the existing LangGraph organization agent's plan() step (scan -> profile
-> propose_scheme -> plan_moves, then it pauses at the human-approval
interrupt) and returns just the proposed scheme: cluster name, rationale, and
the real, currently-valid file paths under it. plan() moves nothing -- see
modules/agentic/contracts/organization_agent.py -- so this is purely a
clustering view, not the plan/approve/execute/undo workflow. Nothing here
calls execute() or undo(); no files ever move as a result of this route.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from omnifile.apps.api.dependencies import get_worker_config

if TYPE_CHECKING:
    from omnifile.config.worker import WorkerConfig

logger = logging.getLogger(__name__)

router = APIRouter()


class OrganizeRequest(BaseModel):
    path: str


class OrganizeFileOut(BaseModel):
    path: str
    name: str


class OrganizeFolderOut(BaseModel):
    name: str
    rationale: str
    files: list[OrganizeFileOut]


class OrganizeResponse(BaseModel):
    folders: list[OrganizeFolderOut]
    warnings: list[str]


@router.post("/organize")
def analyze_organization(
    payload: OrganizeRequest,
    worker_config: "WorkerConfig" = Depends(get_worker_config),
) -> OrganizeResponse:
    folder = Path(payload.path)
    if not folder.exists() or not folder.is_dir():
        raise HTTPException(status_code=404, detail=f"Folder not found: {folder}")

    from omnifile.modules.agentic.application.factory import build_organization_agent

    # Built fresh per request, not a startup singleton: plan() compiles a new
    # LangGraph thread and pauses it at the approval interrupt every call --
    # keeping that alive across requests would need real session/thread
    # management this read-only clustering view has no use for. The cost is
    # one graph compile per click of "Analyze Organization", which is cheap.
    agent = build_organization_agent(worker_config)
    plan = agent.plan(folder)

    logger.info("Organization analysis for %s: %d cluster(s).", folder, len(plan.scheme))
    return OrganizeResponse(
        folders=[
            OrganizeFolderOut(
                name=sf.name,
                rationale=sf.rationale,
                files=[
                    OrganizeFileOut(path=str(p), name=Path(p).name) for p in sf.file_paths
                ],
            )
            for sf in plan.scheme
        ],
        warnings=plan.warnings,
    )
