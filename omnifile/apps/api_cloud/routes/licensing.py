"""Omni balance + license activation -- cloud's half of task §9.

Same verify-then-redeem logic as apps/api/routes/licensing.py
(modules/licensing.application.activation_service), scoped to the
authenticated user's own tenant database via TenantServices -- never a
client-supplied tenant id, same as every other cloud route.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from omnifile.apps.api_cloud.dependencies import get_tenant_services
from omnifile.apps.api_shared.wire import (
    LicenseStatusOut,
    OmniFileUsageOut,
    OmniUsageOut,
)
from omnifile.modules.licensing.application.activation_service import (
    InvalidLicenseKeyError,
    LicenseAlreadyRedeemedError,
    activate_license_key,
)

if TYPE_CHECKING:
    from omnifile.apps.api_cloud.tenant_services import TenantServices

router = APIRouter()


class LicenseActivateIn(BaseModel):
    key: str


@router.post("/license/activate")
def activate_license(
    payload: LicenseActivateIn,
    services: "TenantServices" = Depends(get_tenant_services),
) -> LicenseStatusOut:
    try:
        balance = activate_license_key(
            payload.key, services.license_store, services.omni_pricing
        )
    except InvalidLicenseKeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LicenseAlreadyRedeemedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return LicenseStatusOut(
        omniLimit=balance.omni_limit,
        omnisConsumed=balance.omnis_consumed,
        omnisRemaining=balance.remaining,
    )


@router.get("/license/status")
def license_status(
    services: "TenantServices" = Depends(get_tenant_services),
) -> LicenseStatusOut:
    balance = services.license_store.get_balance()
    return LicenseStatusOut(
        omniLimit=balance.omni_limit,
        omnisConsumed=balance.omnis_consumed,
        omnisRemaining=balance.remaining,
    )


@router.get("/license/usage")
def license_usage(
    path: str = "",
    services: "TenantServices" = Depends(get_tenant_services),
) -> OmniUsageOut:
    job_ids = services.metadata_db.list_job_ids_by_path_prefix(path)
    records = services.license_store.get_usage_by_jobs(job_ids)
    pricing = services.omni_pricing

    files: list[OmniFileUsageOut] = []
    text_omnis = 0
    image_omnis = 0
    for record in records:
        text_omnis += record.chunk_count * pricing.chunk_cost
        image_omnis += record.image_count * pricing.image_cost

        meta = services.metadata_db.get_by_job_id(record.job_id)
        files.append(
            OmniFileUsageOut(
                jobId=record.job_id,
                path=str(meta.basic.path) if meta else "",
                chunkCount=record.chunk_count,
                imageCount=record.image_count,
                omnisCharged=record.omnis_charged,
            )
        )
    files.sort(key=lambda f: f.omnisCharged, reverse=True)

    return OmniUsageOut(
        totalOmnis=text_omnis + image_omnis,
        textOmnis=text_omnis,
        imageOmnis=image_omnis,
        files=files,
    )
