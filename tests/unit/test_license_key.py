"""License key signing/verification: base64url(payload).base64url(sig),
Ed25519-signed, no expiry (a key is bought once, never goes stale).

Pure, no database.
"""
from __future__ import annotations

import base64
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

from omnifile.modules.licensing.domain.license_key import (
    InvalidLicenseKeyError,
    sign_license_key,
    verify_license_key,
)


@pytest.fixture
def keypair():
    private_key = Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
    ).decode("utf-8")
    public_pem = private_key.public_key().public_bytes(
        Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
    ).decode("utf-8")
    return private_pem, public_pem


def test_valid_key_verifies(keypair):
    private_pem, public_pem = keypair
    key = sign_license_key("lic-1", 500, private_pem)

    payload = verify_license_key(key, public_pem)

    assert payload.license_id == "lic-1"
    assert payload.omni_amount == 500


def test_tampered_payload_is_rejected(keypair):
    private_pem, public_pem = keypair
    key = sign_license_key("lic-1", 500, private_pem)
    payload_part, signature_part = key.split(".")

    tampered_payload = base64.urlsafe_b64encode(
        json.dumps({"license_id": "lic-1", "omni_amount": 999999}).encode()
    ).rstrip(b"=").decode()
    tampered_key = f"{tampered_payload}.{signature_part}"

    with pytest.raises(InvalidLicenseKeyError):
        verify_license_key(tampered_key, public_pem)


def test_wrong_public_key_is_rejected(keypair):
    _, public_pem = keypair
    other_private_pem = Ed25519PrivateKey.generate().private_bytes(
        Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
    ).decode("utf-8")
    key = sign_license_key("lic-1", 500, other_private_pem)

    with pytest.raises(InvalidLicenseKeyError):
        verify_license_key(key, public_pem)


def test_malformed_key_is_rejected(keypair):
    _, public_pem = keypair
    with pytest.raises(InvalidLicenseKeyError):
        verify_license_key("not-a-valid-key", public_pem)


def test_missing_public_key_is_rejected(keypair):
    private_pem, _ = keypair
    key = sign_license_key("lic-1", 500, private_pem)
    with pytest.raises(InvalidLicenseKeyError):
        verify_license_key(key, "")


def test_non_positive_omni_amount_is_rejected(keypair):
    private_pem, public_pem = keypair
    key = sign_license_key("lic-1", 0, private_pem)
    with pytest.raises(InvalidLicenseKeyError):
        verify_license_key(key, public_pem)
