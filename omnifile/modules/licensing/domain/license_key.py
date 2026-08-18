"""
License key signing format + verification.

Purpose:
    A license key is minted on another platform (task §9 -- this app never
    creates one) and redeemed here through POST /license/activate. This
    module is the ONLY place that knows the wire format, so verification
    logic never gets duplicated across the two apps' routes.

Format:
    ``base64url(json_payload) + "." + base64url(signature)``, signed with
    Ed25519 (the same ``cryptography`` package already used for Fernet in
    apps/api_cloud/drive_store.py). The payload is exactly
    ``{"license_id": str, "omni_amount": int}`` -- deliberately no
    ``expires_at``: a key is bought once, tops up a balance, and never goes
    stale (see modules/licensing/contracts/license_store.py's docstring).

Depends on: the ``cryptography`` package (already a project dependency).
Called by:
    - modules/licensing/application/activation_service.py (verification)
    - tests/ fixtures (sign_license_key, for exercising redemption without a
      real external issuing platform)
"""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import load_pem_public_key


class InvalidLicenseKeyError(ValueError):
    """The key is malformed, unsigned, or fails signature verification."""


@dataclass(frozen=True)
class LicensePayload:
    license_id: str
    omni_amount: int


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def verify_license_key(key: str, public_key_pem: str) -> LicensePayload:
    """Verify ``key``'s signature against ``public_key_pem`` and return its
    payload. Raises InvalidLicenseKeyError for any malformed input, a bad
    signature, or a payload missing/mistyping its required fields -- callers
    never need to distinguish those cases, all of them mean "reject this
    key."
    """
    if not public_key_pem:
        raise InvalidLicenseKeyError("No license public key configured.")

    try:
        payload_part, signature_part = key.split(".")
    except ValueError as exc:
        raise InvalidLicenseKeyError("License key must have exactly one '.'") from exc

    try:
        payload_bytes = _b64url_decode(payload_part)
        signature = _b64url_decode(signature_part)
    except Exception as exc:  # noqa: BLE001 - any decode failure is "malformed"
        raise InvalidLicenseKeyError("License key is not valid base64url.") from exc

    try:
        public_key = load_pem_public_key(public_key_pem.encode("utf-8"))
        if not isinstance(public_key, Ed25519PublicKey):
            raise InvalidLicenseKeyError("Configured license public key is not Ed25519.")
        public_key.verify(signature, payload_bytes)
    except InvalidSignature as exc:
        raise InvalidLicenseKeyError("License key signature is invalid.") from exc
    except InvalidLicenseKeyError:
        raise
    except Exception as exc:  # noqa: BLE001 - malformed PEM/key material, etc.
        raise InvalidLicenseKeyError("Could not verify license key.") from exc

    try:
        payload = json.loads(payload_bytes.decode("utf-8"))
        license_id = payload["license_id"]
        omni_amount = payload["omni_amount"]
        if not isinstance(license_id, str) or not license_id:
            raise ValueError("license_id must be a non-empty string")
        if not isinstance(omni_amount, int) or isinstance(omni_amount, bool) or omni_amount <= 0:
            raise ValueError("omni_amount must be a positive integer")
    except (KeyError, ValueError, json.JSONDecodeError) as exc:
        raise InvalidLicenseKeyError(f"Malformed license key payload: {exc}") from exc

    return LicensePayload(license_id=license_id, omni_amount=omni_amount)


def sign_license_key(license_id: str, omni_amount: int, private_key_pem: str) -> str:
    """Mint a signed license key. NOT used by any app route (license
    creation happens on another platform per task §9) -- exists so tests can
    exercise POST /license/activate end to end without a real issuing
    platform, and as a reference implementation of the wire format for
    whoever builds that platform.
    """
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    private_key = load_pem_private_key(private_key_pem.encode("utf-8"), password=None)
    if not isinstance(private_key, Ed25519PrivateKey):
        raise ValueError("private_key_pem must be an Ed25519 private key.")

    payload_bytes = json.dumps(
        {"license_id": license_id, "omni_amount": omni_amount}, separators=(",", ":")
    ).encode("utf-8")
    signature = private_key.sign(payload_bytes)
    return f"{_b64url_encode(payload_bytes)}.{_b64url_encode(signature)}"
