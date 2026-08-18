"""
Omni pricing: the single place that turns "N chunks, M images" into a cost.

Purpose:
    The whole point of this module: one function, so nothing else in the
    pipeline ever writes ``omnis += 1`` inline. Pricing is read from
    OmniPricingConfig (config/omni.py), so changing it later is a config
    change, never a change to this function or its callers (task §11).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from omnifile.config.omni import OmniPricingConfig


def calculate_omni_cost(
    chunk_count: int, image_count: int, pricing: "OmniPricingConfig"
) -> int:
    """Cost in Omnis for ``chunk_count`` text chunks and ``image_count``
    indexable images, per ``pricing``. Pure; no I/O, no rounding surprises
    (all inputs and the result are plain ints)."""
    return chunk_count * pricing.chunk_cost + image_count * pricing.image_cost
