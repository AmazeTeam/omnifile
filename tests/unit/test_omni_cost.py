"""Omni pricing: chunks*chunk_cost + images*image_cost, and nothing else.

Pure, no database -- task §13's calculation matrix.
"""
from __future__ import annotations

import pytest

from omnifile.config.omni import OmniPricingConfig
from omnifile.modules.licensing.domain.omni_cost import calculate_omni_cost


@pytest.mark.parametrize(
    "chunks,images,expected",
    [
        (0, 0, 0),
        (10, 0, 10),
        (0, 5, 10),
        (10, 5, 20),
    ],
)
def test_default_pricing_matrix(chunks, images, expected):
    pricing = OmniPricingConfig()
    assert calculate_omni_cost(chunks, images, pricing) == expected


def test_pricing_is_not_hardcoded():
    """Changing chunk_cost/image_cost changes the result -- proves the
    formula reads from config rather than baking in 1/2 (task §11)."""
    pricing = OmniPricingConfig(chunk_cost=2, image_cost=5)
    assert calculate_omni_cost(10, 5, pricing) == 10 * 2 + 5 * 5


def test_zero_cost_pricing():
    pricing = OmniPricingConfig(chunk_cost=0, image_cost=0)
    assert calculate_omni_cost(100, 100, pricing) == 0
