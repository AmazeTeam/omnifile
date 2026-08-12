"""
Omni pricing configuration.

Purpose:
    The one place the "1 Omni per chunk, 2 per image" pricing rule (and the
    public key used to verify redeemed license keys) is declared, so
    changing the rule later is a config change, never a change to the
    workers that call modules/licensing/domain/omni_cost.py (task §11).
    Same shape as ImageAnalysisConfig: a plain dataclass, secrets read from
    the environment once at startup.

Depended on by:
    - modules/text_indexing/application/stage_workers.py (EmbeddingWorker,
      StorageWorker): read chunk_cost/image_cost via calculate_omni_cost.
    - modules/licensing/application/activation_service.py: reads
      license_public_key to verify a redeemed key's signature.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass
class OmniPricingConfig:
    """Tunables for Omni usage accounting."""

    # Every text chunk costs this many Omnis.
    chunk_cost: int = 1

    # Every VLM-indexable image costs this many Omnis (decorative images the
    # VLM judged non-indexable cost 0 -- see modules/image_analysis).
    image_cost: int = 2

    # PEM-encoded Ed25519 public key used to verify a redeemed license key's
    # signature (modules/licensing/domain/license_key.py). No credentials in
    # source: read from OMNI_LICENSE_PUBLIC_KEY at startup. The matching
    # private key belongs to the external platform that issues license keys
    # (task §9) -- never present in this codebase.
    license_public_key: str | None = field(
        default_factory=lambda: os.environ.get("OMNI_LICENSE_PUBLIC_KEY")
    )
