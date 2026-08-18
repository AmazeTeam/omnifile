"""
License key activation: verify the signature, then redeem the balance.

Purpose:
    The one place that combines license_key.verify_license_key with
    LicenseStore.redeem, so both apps' POST /license/activate routes call
    the same logic instead of re-implementing "verify then redeem" twice.

Called by: apps/api/routes/licensing.py, apps/api_cloud/routes/licensing.py.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from omnifile.modules.licensing.domain.license_key import (
    InvalidLicenseKeyError,
    verify_license_key,
)

if TYPE_CHECKING:
    from omnifile.config.omni import OmniPricingConfig
    from omnifile.modules.licensing.contracts.license_store import (
        LicenseStore,
        OmniBalance,
    )

__all__ = ["InvalidLicenseKeyError", "activate_license_key"]


def activate_license_key(
    key: str, license_store: "LicenseStore", pricing: "OmniPricingConfig"
) -> "OmniBalance":
    """Verify ``key`` against the configured public key, then redeem it.

    Raises InvalidLicenseKeyError (unchanged, re-exported) if the key is
    malformed or fails signature verification -- callers (the API routes)
    turn that into a 400. Redeeming is itself idempotent (LicenseStore.redeem),
    so calling this twice with the same valid key tops up the balance once.
    """
    payload = verify_license_key(key, pricing.license_public_key or "")
    return license_store.redeem(payload.license_id, payload.omni_amount)
