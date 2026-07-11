"""
Housekeeping worker (maintenance & recovery).

Purpose:
    Periodic maintenance that runs independently of the pipeline stages:
    cleans buffered artifacts of completed jobs, and recovers jobs that are
    stuck (exceeded a stage timeout) or failed, according to the error policy.

Where it fits in the pipeline:
    Runs beside the pipeline; it never processes documents. It keeps the buffers
    clean and returns recoverable jobs to a queued state so stage workers retry.

Depends on (existing components):
    - buffer.contracts.buffer.IJobQueue        (JobsBuffer): status + retry fields
    - buffer.contracts.buffer.IArtifactBuffer   (Metadata/Chunks/Vector buffers): cleanup
    - config.schemas.JobStatus
    - config.error_policies.resolve_policy      : retry/kill decision
    - apps/scheduler/config.py (SchedulerConfig)

Called by:
    - apps/scheduler/main.py (the scheduler loop).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from omnifile.apps.scheduler.config import SchedulerConfig
    from omnifile.modules.buffer.contracts.buffer import IArtifactBuffer, IJobQueue


class HousekeepingWorker:
    """
    Responsibility:
        One maintenance pass: (1) delete buffered artifacts of jobs that are
        ``done``; (2) handle stuck jobs (timed-out ``*-ing`` states); (3) handle
        ``failed`` jobs per their error policy (retry with backoff, or kill).

    Collaborators:
        JobsBuffer (IJobQueue); the three artifact buffers (IArtifactBuffer);
        error_policies.resolve_policy; SchedulerConfig.

    Expected lifecycle:
        Long-lived; created by the scheduler runtime and its ``sweep`` invoked on
        a timer.
    """

    def __init__(
        self,
        jobs: "IJobQueue",
        metadata_buffer: "IArtifactBuffer",
        chunks_buffer: "IArtifactBuffer",
        vector_buffer: "IArtifactBuffer",
        config: "SchedulerConfig",
    ) -> None:
        """
        Purpose: inject collaborators (no work here).
        Inputs: jobs, the three artifact buffers, config.
        Outputs: None.
        Called by: apps/scheduler/main.py.
        """
        raise NotImplementedError("Implementation pending")

    def sweep(self) -> None:
        """
        Purpose: run one full maintenance pass.
        Inputs: none. Outputs: None.
        Expected behavior:
            # TODO:
            # 1. CLEANUP: for jobs in JobStatus.DONE past the retention window,
            #    delete their rows from the metadata/chunks/vector buffers.
            # 2. STUCK: for jobs sitting in a '*-ing' state past the stage timeout,
            #    reset them to the matching 'queued_*' state (bounded by retries).
            # 3. FAILED: for JobStatus.FAILED jobs, resolve_policy(error_code) and
            #    either re-queue (increment retry_count, set retry_after) or leave
            #    them failed; surface WARN/ALERT severities.
            # Must not touch jobs that are actively being processed.
        Calls: IJobQueue, IArtifactBuffer, error_policies.resolve_policy.
        Called by: the scheduler loop.
        """
        raise NotImplementedError("Implementation pending")
