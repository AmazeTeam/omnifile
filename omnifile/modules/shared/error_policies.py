"""
Error-recovery policy table.

Purpose:
    Configuration layer that maps a stage failure (an error code) to a recovery
    decision: whether to retry, how many times, how long to wait, and how loudly
    to report it. Separates *what went wrong* (set by workers) from *what to do
    about it* (executed by Housekeeping).

Where it fits in the pipeline:
    Workers classify a failure and store an error code on the job; the
    HousekeepingWorker looks the code up here to decide retry vs. kill.

Depended on by:
    - apps/scheduler/housekeeping.py (HousekeepingWorker)
    - the stage workers (to reference known error codes when recording failures)
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ErrorSeverity(str, Enum):
    """How a failure should be surfaced to the user/dashboard."""

    SILENT = "silent"
    WARN = "warn"
    ALERT = "alert"


class ErrorStage(str, Enum):
    """Pipeline stage a failure originated in."""

    DISCOVERY = "discovery"
    EXTRACTION = "extraction"
    IMAGE_ANALYSIS = "image_analysis"
    EMBEDDING = "embedding"
    STORAGE = "storage"
    LICENSING = "licensing"


@dataclass(frozen=True)
class ErrorPolicy:
    """
    Responsibility:
        Immutable recovery rule for a single error code.

    Collaborators:
        Looked up by HousekeepingWorker via ``resolve_policy``.

    Expected lifecycle:
        Defined once as constants in ERROR_POLICIES; never mutated at runtime.
    """

    stage: ErrorStage
    is_retryable: bool
    max_retries: int
    retry_after_seconds: int
    severity: ErrorSeverity
    description: str


# Well-known error codes the stage workers stamp onto a failed job. Kept as
# module constants so producers (workers) and the consumer (housekeeping) agree
# on the exact strings.
ERR_EXTRACT_UNSUPPORTED = "ERR_EXTRACT_UNSUPPORTED"
ERR_EXTRACT_CORRUPT = "ERR_EXTRACT_CORRUPT"
ERR_EXTRACT_LOCKED_FILE = "ERR_EXTRACT_LOCKED_FILE"
ERR_EXTRACT_EMPTY = "ERR_EXTRACT_EMPTY"
ERR_EXTRACT_FAILED = "ERR_EXTRACT_FAILED"

ERR_IMAGE_ANALYSIS_UNSUPPORTED = "ERR_IMAGE_ANALYSIS_UNSUPPORTED"
ERR_IMAGE_ANALYSIS_FAILED = "ERR_IMAGE_ANALYSIS_FAILED"

ERR_EMBED_OOM = "ERR_EMBED_OOM"
ERR_EMBED_FAILED = "ERR_EMBED_FAILED"

ERR_STORE_DISK_FULL = "ERR_STORE_DISK_FULL"
ERR_STORE_VECTOR_DB_LOCK = "ERR_STORE_VECTOR_DB_LOCK"
ERR_STORE_FAILED = "ERR_STORE_FAILED"

ERR_DISCOVERY_FAILED = "ERR_DISCOVERY_FAILED"

ERR_INSUFFICIENT_OMNI_ALLOWANCE = "ERR_INSUFFICIENT_OMNI_ALLOWANCE"


# Conservative fallback for codes not found in the registry: retry a few times
# with a modest delay and surface it as a warning, so an unknown failure is
# neither silently dropped nor retried forever.
DEFAULT_POLICY = ErrorPolicy(
    stage=ErrorStage.EXTRACTION,
    is_retryable=True,
    max_retries=3,
    retry_after_seconds=60,
    severity=ErrorSeverity.WARN,
    description="Unknown error code; conservative default recovery policy.",
)


# Registry of error code -> policy. Pure data mapping (no logic).
ERROR_POLICIES: "dict[str, ErrorPolicy]" = {
    # ── Extraction ────────────────────────────────────────────────────────
    # A file type we cannot parse never succeeds on retry -> give up loudly.
    ERR_EXTRACT_UNSUPPORTED: ErrorPolicy(
        stage=ErrorStage.EXTRACTION,
        is_retryable=False,
        max_retries=0,
        retry_after_seconds=0,
        severity=ErrorSeverity.WARN,
        description="No extractor registered for this file type.",
    ),
    # A corrupt document will not fix itself; stop and warn.
    ERR_EXTRACT_CORRUPT: ErrorPolicy(
        stage=ErrorStage.EXTRACTION,
        is_retryable=False,
        max_retries=0,
        retry_after_seconds=0,
        severity=ErrorSeverity.WARN,
        description="File is corrupt or unreadable by its extractor.",
    ),
    # A locked file is usually transient (another process has it open).
    ERR_EXTRACT_LOCKED_FILE: ErrorPolicy(
        stage=ErrorStage.EXTRACTION,
        is_retryable=True,
        max_retries=5,
        retry_after_seconds=120,
        severity=ErrorSeverity.WARN,
        description="File was locked/in use; retry after a short delay.",
    ),
    # Extractor produced no text (e.g. scanned-image PDF). Not worth retrying.
    ERR_EXTRACT_EMPTY: ErrorPolicy(
        stage=ErrorStage.EXTRACTION,
        is_retryable=False,
        max_retries=0,
        retry_after_seconds=0,
        severity=ErrorSeverity.SILENT,
        description="Extraction yielded no text content.",
    ),
    ERR_EXTRACT_FAILED: ErrorPolicy(
        stage=ErrorStage.EXTRACTION,
        is_retryable=True,
        max_retries=3,
        retry_after_seconds=60,
        severity=ErrorSeverity.WARN,
        description="Generic extraction failure.",
    ),
    # ── Image Analysis (scaffolding; stage not yet wired) ──────────────────
    ERR_IMAGE_ANALYSIS_UNSUPPORTED: ErrorPolicy(
        stage=ErrorStage.IMAGE_ANALYSIS,
        is_retryable=False,
        max_retries=0,
        retry_after_seconds=0,
        severity=ErrorSeverity.WARN,
        description="Image format/content not supported by any analyzer.",
    ),
    ERR_IMAGE_ANALYSIS_FAILED: ErrorPolicy(
        stage=ErrorStage.IMAGE_ANALYSIS,
        is_retryable=True,
        max_retries=3,
        retry_after_seconds=60,
        severity=ErrorSeverity.WARN,
        description="Generic image analysis failure.",
    ),
    # ── Embedding ─────────────────────────────────────────────────────────
    # Out-of-memory is often recoverable once other work drains; back off longer.
    ERR_EMBED_OOM: ErrorPolicy(
        stage=ErrorStage.EMBEDDING,
        is_retryable=True,
        max_retries=3,
        retry_after_seconds=300,
        severity=ErrorSeverity.ALERT,
        description="Embedding model ran out of memory.",
    ),
    ERR_EMBED_FAILED: ErrorPolicy(
        stage=ErrorStage.EMBEDDING,
        is_retryable=True,
        max_retries=3,
        retry_after_seconds=60,
        severity=ErrorSeverity.WARN,
        description="Generic embedding failure.",
    ),
    # ── Storage ───────────────────────────────────────────────────────────
    # Disk full needs operator attention but may clear; alert and retry slowly.
    ERR_STORE_DISK_FULL: ErrorPolicy(
        stage=ErrorStage.STORAGE,
        is_retryable=True,
        max_retries=5,
        retry_after_seconds=300,
        severity=ErrorSeverity.ALERT,
        description="Storage backend is out of disk space.",
    ),
    # A transient lock on the vector DB; retry quickly a few times.
    ERR_STORE_VECTOR_DB_LOCK: ErrorPolicy(
        stage=ErrorStage.STORAGE,
        is_retryable=True,
        max_retries=5,
        retry_after_seconds=30,
        severity=ErrorSeverity.WARN,
        description="Vector store was locked; retry shortly.",
    ),
    ERR_STORE_FAILED: ErrorPolicy(
        stage=ErrorStage.STORAGE,
        is_retryable=True,
        max_retries=3,
        retry_after_seconds=60,
        severity=ErrorSeverity.WARN,
        description="Generic persistence failure.",
    ),
    # ── Discovery ─────────────────────────────────────────────────────────
    ERR_DISCOVERY_FAILED: ErrorPolicy(
        stage=ErrorStage.DISCOVERY,
        is_retryable=True,
        max_retries=3,
        retry_after_seconds=60,
        severity=ErrorSeverity.WARN,
        description="Generic discovery failure.",
    ),
    # ── Licensing ─────────────────────────────────────────────────────────
    # Retrying gains nothing without more Omni balance -- not retryable, and
    # the job's reservation is refunded immediately (never left charged for
    # rejected work). Re-indexing the file later (once more balance is
    # redeemed) starts fresh, same as any other permanently-failed job.
    ERR_INSUFFICIENT_OMNI_ALLOWANCE: ErrorPolicy(
        stage=ErrorStage.LICENSING,
        is_retryable=False,
        max_retries=0,
        retry_after_seconds=0,
        severity=ErrorSeverity.WARN,
        description="Indexing this file would exceed the remaining Omni balance.",
    ),
}


def resolve_policy(error_code: str) -> ErrorPolicy:
    """
    Purpose:
        Return the recovery policy for an error code, applying a safe default
        for unknown codes.
    Inputs:
        error_code: the code a worker stored on a failed job.
    Outputs:
        ErrorPolicy for the code.
    Called by: apps/scheduler/housekeeping.py (HousekeepingWorker).
    Calls: none (pure lookup).
    """
    if not error_code:
        return DEFAULT_POLICY
    return ERROR_POLICIES.get(error_code, DEFAULT_POLICY)
