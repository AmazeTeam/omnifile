"""Model recommendation logic -- pure, no I/O, so it's trivially unit-tested.

Machine detection (infrastructure/machine_spec.py) and the model catalog
(here) are deliberately separate: detection has a real dependency (psutil),
the recommendation table doesn't, and keeping them apart is what makes this
file importable and testable without psutil installed at all.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Role = Literal["llm", "vlm", "embedding"]


@dataclass(frozen=True)
class MachineSpec:
    total_ram_gb: float
    cpu_arch: str  # e.g. "arm64", "x86_64", "AMD64"
    os_name: str  # platform.system(): "Darwin", "Windows", "Linux"
    cpu_cores: int


@dataclass(frozen=True)
class ModelRecommendation:
    role: Role
    model: str
    min_ram_gb: float
    approx_size_gb: float
    notes: str


# Ordered smallest-to-largest per role so the UI can show cheapest-first.
# RAM thresholds are deliberately conservative (model weights + KV cache +
# OS/app headroom, not just the raw weight size) -- a recommendation that
# leaves no headroom for anything else running is not a good recommendation.
_CATALOG: list[ModelRecommendation] = [
    ModelRecommendation("llm", "llama3.2:1b", 4, 1.3, "Fits almost any machine; lower quality answers."),
    ModelRecommendation("llm", "llama3.2:3b", 6, 2.0, "Noticeably better than 1b, still light."),
    ModelRecommendation("llm", "llama3.1:8b", 8, 4.7, "Good balance of quality and speed on 8GB+."),
    ModelRecommendation("llm", "qwen2.5:14b", 16, 9.0, "Stronger reasoning, needs 16GB+."),
    ModelRecommendation("llm", "llama3.1:70b", 48, 40.0, "Workstation-class machines only."),
    ModelRecommendation("vlm", "qwen2.5vl:3b", 6, 3.2, "Lightweight captioning + OCR."),
    ModelRecommendation("vlm", "qwen2.5vl:7b", 12, 6.0, "Matches ImageAnalysisConfig's Ollama default."),
    ModelRecommendation("vlm", "llama3.2-vision:11b", 16, 7.9, "Stronger diagram/chart reading."),
    ModelRecommendation("embedding", "nomic-embed-text", 4, 0.3, "Fast, solid general-purpose embeddings."),
    ModelRecommendation("embedding", "mxbai-embed-large", 6, 0.7, "Higher quality, larger and slower."),
]


def recommend(spec: MachineSpec, role: "Role | None" = None) -> list[ModelRecommendation]:
    """Every catalog entry the machine can reasonably run, optionally
    filtered to one role. Order is preserved (smallest-first within a role)."""
    return [
        r
        for r in _CATALOG
        if r.min_ram_gb <= spec.total_ram_gb and (role is None or r.role == role)
    ]
