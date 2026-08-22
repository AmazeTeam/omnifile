"""Mint a local Omni test license -- for developer/local-testing use only.

License creation is deliberately NOT part of the app itself (see
docs/task - omni accounting.md, "License creation is done on another
platform"): the app only verifies and redeems a key someone else signed. This
script fills that gap for local development, where there is no real issuing
platform to talk to.

Two things it can do:

  1. No keypair given -> generates a fresh Ed25519 keypair, prints both PEMs,
     and signs one test license with it. Do this once per dev machine/team.
  2. --private-key-file given -> signs another test license with an existing
     keypair (e.g. a shared dev keypair everyone's local backend already
     trusts), without minting a new one.

Usage (from the repo root, with the venv active):

    python scripts/mint_dev_license.py
    python scripts/mint_dev_license.py --omni-amount 500000 --license-id ci-runner
    python scripts/mint_dev_license.py --private-key-file dev_license_private.pem

Then:
  1. Put the printed PUBLIC key in your (gitignored) .env as
     OMNI_LICENSE_PUBLIC_KEY (see .env.example for the exact format --
     double-quoted, \\n-escaped, since a .env value can't contain a literal
     newline).
  2. Restart the backend so it picks up the new env var.
  3. POST the printed license key to /license/activate (or use `curl`,
     printed below) to credit your local Omni balance.

The PRIVATE key must never be committed or put in .env -- anyone holding it
can mint themselves unlimited Omnis against any backend trusting the matching
public key. Share it with teammates over a secure channel (password manager,
not Slack/email), or just let each dev generate their own -- either is fine
for local testing.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
from cryptography.hazmat.primitives.serialization import (  # noqa: E402
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
    load_pem_private_key,
)

from omnifile.modules.licensing.domain.license_key import sign_license_key  # noqa: E402


def _escape_for_dotenv(pem: str) -> str:
    """PEM has real newlines; a .env value can't -- python-dotenv resolves a
    literal ``\\n`` inside a double-quoted value back to a real newline on
    load (see omnifile/config/env.py), so that's the format to print."""
    return "\\n".join(pem.strip().splitlines())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--private-key-file",
        type=Path,
        default=None,
        help="Existing Ed25519 private key (PEM) to sign with, instead of generating a new one.",
    )
    parser.add_argument("--license-id", default="local-dev", help="Arbitrary label for this license.")
    parser.add_argument(
        "--omni-amount", type=int, default=1_000_000, help="Omnis to credit on activation."
    )
    args = parser.parse_args()

    if args.private_key_file:
        private_key_pem = args.private_key_file.read_text()
        private_key = load_pem_private_key(private_key_pem.encode(), password=None)
        if not isinstance(private_key, Ed25519PrivateKey):
            parser.error(f"{args.private_key_file} is not an Ed25519 private key.")
        print(f"Signing with existing keypair from {args.private_key_file}.\n")
    else:
        private_key = Ed25519PrivateKey.generate()
        private_key_pem = private_key.private_bytes(
            Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
        ).decode()
        public_key_pem = private_key.public_key().public_bytes(
            Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
        ).decode()

        print("Generated a new dev keypair.\n")
        print("PRIVATE key -- keep this out of git and .env; save it somewhere")
        print("secure if you want to mint more licenses later or share with a")
        print("teammate over a secure channel:\n")
        print(private_key_pem)
        print("PUBLIC key -- safe to share/commit (verification-only). Add this")
        print("line to your .env:\n")
        print(f'OMNI_LICENSE_PUBLIC_KEY="{_escape_for_dotenv(public_key_pem)}"\n')

    key = sign_license_key(args.license_id, args.omni_amount, private_key_pem)

    print(f"Signed license key ({args.omni_amount:,} Omnis, id={args.license_id!r}):\n")
    print(key)
    print("\nActivate it against a running backend:\n")
    print(
        "curl -X POST http://127.0.0.1:8000/license/activate "
        f'-H "Content-Type: application/json" -d \'{{"key": "{key}"}}\''
    )


if __name__ == "__main__":
    main()
