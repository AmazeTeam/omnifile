"""Detects the local machine's RAM/CPU, for model recommendations.

psutil over stdlib platform: platform gives architecture/OS name portably,
but has no portable way to read total RAM -- psutil.virtual_memory() is the
standard cross-platform answer (macOS, Windows, Linux alike), which is the
whole reason it's a new dependency here.
"""
from __future__ import annotations

import platform

import psutil

from omnifile.modules.model_management.domain.recommendations import MachineSpec


def detect() -> MachineSpec:
    return MachineSpec(
        total_ram_gb=round(psutil.virtual_memory().total / (1024**3), 1),
        cpu_arch=platform.machine(),
        os_name=platform.system(),
        cpu_cores=psutil.cpu_count(logical=False) or psutil.cpu_count(logical=True) or 1,
    )
