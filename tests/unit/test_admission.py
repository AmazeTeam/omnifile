"""Pause/resume semantics, at the seam every worker asks through.

These are pure: no database, no threads-under-test beyond the orchestrator's
own, so they run anywhere. The behaviour they pin down is the part that is easy
to regress silently -- a pause that only sets a flag, or one that abandons work
mid-flight.
"""
from __future__ import annotations

import threading
import time

from omnifile.config.worker import WorkerConfig
from omnifile.modules.text_indexing.application.admission import AdmissionGate
from omnifile.modules.text_indexing.application.worker_orchestrator import (
    WorkerOrchestrator,
)


class CountingWorker:
    """Records how many times it was allowed to run, and how long each run took."""

    def __init__(self, run_duration: float = 0.0) -> None:
        self.runs = 0
        self.completed = 0
        self._duration = run_duration
        self._lock = threading.Lock()

    def run_once(self) -> bool:
        with self._lock:
            self.runs += 1
        if self._duration:
            time.sleep(self._duration)
        with self._lock:
            self.completed += 1
        return True


def test_gate_starts_open_and_toggles():
    gate = AdmissionGate()
    assert gate.may_admit() is True
    assert gate.is_paused is False

    gate.pause()
    assert gate.may_admit() is False
    assert gate.is_paused is True

    gate.resume()
    assert gate.may_admit() is True


def test_pause_and_resume_are_idempotent():
    gate = AdmissionGate()
    gate.pause()
    gate.pause()
    assert gate.is_paused is True
    gate.resume()
    gate.resume()
    assert gate.is_paused is False


def test_paused_gate_stops_workers_claiming_new_work():
    gate = AdmissionGate()
    worker = CountingWorker()
    config = WorkerConfig(poll_interval_seconds=0.01)
    orchestrator = WorkerOrchestrator([(worker, 1)], config, gate=gate)

    orchestrator.start()
    try:
        time.sleep(0.2)
        assert worker.runs > 0, "worker should run while the gate is open"

        gate.pause()
        # Let any run already underway finish, then take the baseline.
        time.sleep(0.1)
        baseline = worker.runs

        time.sleep(0.3)
        assert worker.runs == baseline, "no new work may be claimed while paused"

        gate.resume()
        time.sleep(0.2)
        assert worker.runs > baseline, "work resumes once the gate reopens"
    finally:
        orchestrator.stop()


def test_pause_never_interrupts_work_already_in_flight():
    """The drain-safety guarantee: pausing mid-run_once still lets it complete.

    This is what makes pause safe to expose at all -- an interrupted run_once
    would leave a job stuck in a '*-ing' state needing recovery.
    """
    gate = AdmissionGate()
    worker = CountingWorker(run_duration=0.3)
    config = WorkerConfig(poll_interval_seconds=0.01)
    orchestrator = WorkerOrchestrator([(worker, 1)], config, gate=gate)

    orchestrator.start()
    try:
        time.sleep(0.05)  # a run_once is now underway
        started = worker.runs
        gate.pause()
        time.sleep(0.5)  # longer than the in-flight run needs
        assert worker.completed == started, "in-flight work must finish, not abort"
    finally:
        orchestrator.stop()


def test_stop_takes_effect_while_paused():
    """A paused engine must still shut down promptly, not block on the gate."""
    gate = AdmissionGate()
    worker = CountingWorker()
    config = WorkerConfig(poll_interval_seconds=0.01)
    orchestrator = WorkerOrchestrator([(worker, 1)], config, gate=gate)

    gate.pause()
    orchestrator.start()
    time.sleep(0.05)

    started = time.monotonic()
    orchestrator.stop(join_timeout=5.0)
    assert time.monotonic() - started < 2.0, "stop must not wait on resume"
