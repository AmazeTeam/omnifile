"""Omni balance + license activation -- desktop's half of task §9.

No local-license-creation code here (that happens on another platform); this
only verifies a signed key and redeems it against the running Omni balance
(modules/licensing). Mirrors apps/api/routes/settings.py's DTO/Depends
pattern.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from omnifile.apps.api.dependencies import (
    get_license_store,
    get_metadata_db,
    get_omni_pricing,
)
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
    from omnifile.config.omni import OmniPricingConfig
    from omnifile.modules.licensing.contracts.license_store import LicenseStore
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB

router = APIRouter()


class LicenseActivateIn(BaseModel):
    key: str


def _status_out(license_store: "LicenseStore") -> LicenseStatusOut:
    balance = license_store.get_balance()
    return LicenseStatusOut(
        omniLimit=balance.omni_limit,
        omnisConsumed=balance.omnis_consumed,
        omnisRemaining=balance.remaining,
    )


@router.post("/license/activate")
def activate_license(
    payload: LicenseActivateIn,
    license_store: "LicenseStore" = Depends(get_license_store),
    pricing: "OmniPricingConfig" = Depends(get_omni_pricing),
) -> LicenseStatusOut:
    try:
        balance = activate_license_key(payload.key, license_store, pricing)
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
    license_store: "LicenseStore" = Depends(get_license_store),
) -> LicenseStatusOut:
    return _status_out(license_store)


@router.get("/license/usage")
def license_usage(
    path: str = "",
    metadata_db: "MetadataDB" = Depends(get_metadata_db),
    license_store: "LicenseStore" = Depends(get_license_store),
    pricing: "OmniPricingConfig" = Depends(get_omni_pricing),
) -> OmniUsageOut:
    """Folder/file Omni breakdown (task §7). ``path`` defaults to "" -- every
    path starts with the empty prefix, so an omitted path reports the whole
    library, exactly like DELETE /index's path-prefix scoping.
    """
    job_ids = metadata_db.list_job_ids_by_path_prefix(path)
    records = license_store.get_usage_by_jobs(job_ids)

    files: list[OmniFileUsageOut] = []
    text_omnis = 0
    image_omnis = 0
    for record in records:
        row_text_omnis = record.chunk_count * pricing.chunk_cost
        row_image_omnis = record.image_count * pricing.image_cost
        text_omnis += row_text_omnis
        image_omnis += row_image_omnis

        meta = metadata_db.get_by_job_id(record.job_id)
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
