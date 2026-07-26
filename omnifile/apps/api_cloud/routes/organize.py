"""POST /organize -- cloud's read-only semantic clustering view, the tenant-
scoped equivalent of desktop's apps/api/routes/organize.py.

Same LangGraph organization agent, same plan()-only contract (scan ->
profile -> propose_scheme -> plan_moves, paused at the approval interrupt;
nothing here calls execute() or undo(), no files ever move) -- the only
difference from desktop is which folder it points at and how that folder is
resolved, both cloud-specific:

Desktop takes an explicit ``path`` in the request body, because a user can
have multiple Library sources and picks one. Cloud has exactly one Drive
folder per tenant, downloaded into ``TenantServices.last_drive_temp_dir`` by
the most recent POST /index (see routes/index.py) -- there is nothing for a
client to choose, so this route takes no body at all. That directory is
guaranteed to still exist and still hold this tenant's actual downloaded
files as long as no newer /index or /index/cancel call has removed it (see
routes/index.py's cleanup-the-previous-run comment); if no index has run yet,
or the tenant's engine is still actively indexing, this 400s rather than
analyzing a folder that's empty, half-written, or gone.
"""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

from omnifile.apps.api_cloud.dependencies import get_tenant_services
from omnifile.apps.api_cloud.tenant_services import TenantServices
from omnifile.apps.api_shared.wire import OrganizeResponse

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/organize")
def analyze_organization(services: TenantServices = Depends(get_tenant_services)) -> OrganizeResponse:
    if services.indexing_engine.status()["active"]:
        raise HTTPException(
            status_code=400, detail="Indexing is still in progress; try again once it finishes."
        )

    folder = services.last_drive_temp_dir
    if folder is None or not folder.is_dir():
        raise HTTPException(
            status_code=400, detail="Index the connected Drive folder first."
        )

    from omnifile.modules.agentic.application.factory import build_organization_agent

    # Built fresh per request, same reasoning as desktop's route: plan()
    # compiles a new LangGraph thread and pauses it at the approval
    # interrupt every call, so there's no session/thread state worth
    # keeping alive between requests for a read-only clustering view.
    agent = build_organization_agent(services.worker_config)
    plan = agent.plan(folder)

    logger.info(
        "Cloud organization analysis for tenant folder %s: %d cluster(s).", folder, len(plan.scheme)
    )
    return OrganizeResponse.from_scheme(plan.scheme, plan.warnings)
