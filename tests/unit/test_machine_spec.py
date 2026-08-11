"""Machine detection and recommendations -- pure/mockable, no real hardware
inspection needed to test the logic itself."""
from __future__ import annotations

from omnifile.modules.model_management.domain.recommendations import MachineSpec, recommend
from omnifile.modules.model_management.infrastructure import machine_spec


def test_detect_reads_psutil_and_platform(monkeypatch):
    class _VMem:
        total = 16 * 1024**3  # 16 GiB

    monkeypatch.setattr(machine_spec.psutil, "virtual_memory", lambda: _VMem())
    monkeypatch.setattr(machine_spec.psutil, "cpu_count", lambda logical=True: 8 if not logical else 16)
    monkeypatch.setattr(machine_spec.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(machine_spec.platform, "system", lambda: "Darwin")

    spec = machine_spec.detect()

    assert spec.total_ram_gb == 16.0
    assert spec.cpu_arch == "arm64"
    assert spec.os_name == "Darwin"
    assert spec.cpu_cores == 8


def test_recommend_filters_by_ram():
    spec = MachineSpec(total_ram_gb=8.0, cpu_arch="x86_64", os_name="Linux", cpu_cores=4)
    recs = recommend(spec)
    assert all(r.min_ram_gb <= 8.0 for r in recs)
    assert any(r.model == "llama3.1:8b" for r in recs)
    assert not any(r.model == "llama3.1:70b" for r in recs)


def test_recommend_filters_by_role():
    spec = MachineSpec(total_ram_gb=64.0, cpu_arch="x86_64", os_name="Linux", cpu_cores=16)
    recs = recommend(spec, role="embedding")
    assert recs
    assert all(r.role == "embedding" for r in recs)


def test_recommend_low_ram_machine_gets_only_smallest_entries():
    spec = MachineSpec(total_ram_gb=2.0, cpu_arch="x86_64", os_name="Linux", cpu_cores=2)
    assert recommend(spec) == []
