"""
Port for Omni balance + usage accounting.

Purpose:
    Everything the pipeline and the API need to know about "how many Omnis
    can still be spent" and "what was spent on which job" -- one running
    balance per database (desktop install / cloud tenant), topped up by
    redeeming license keys, never a per-key limit or expiry (see
    domain/license_key.py's docstring for why).

Depended on by:
    - text_indexing.application.stage_workers (EmbeddingWorker, StorageWorker):
      ensure_reserved/refund, the quota gate itself.
    - apps/api & apps/api_cloud licensing routes: get_balance/redeem/
      get_usage_by_jobs.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime


class LicenseAlreadyRedeemedError(Exception):
    """Raised by ``LicenseStore.redeem`` when ``license_id`` was already
    redeemed previously -- the balance is NOT credited again (redemption
    stays exactly-once), but the caller is told so explicitly rather than
    seeing a silent, indistinguishable-from-first-time success. See
    ``redeem``'s own docstring for the reasoning."""

    def __init__(self, license_id: str) -> None:
        # Deliberately generic, no license_id in the message itself -- this
        # string reaches the user as-is (route -> HTTPException detail ->
        # frontend toast, see apps/api/routes/licensing.py), and a key is
        # not something to echo back at whoever is holding it. license_id
        # stays available as an attribute for server-side logging only.
        super().__init__("This license key has already been redeemed.")
        self.license_id = license_id


@dataclass(frozen=True)
class OmniBalance:
    """The running total: how many Omnis have ever been redeemed, and how
    many of those have been spent. ``remaining`` is derived, never stored."""

    omni_limit: int
    omnis_consumed: int

    @property
    def remaining(self) -> int:
        return self.omni_limit - self.omnis_consumed


@dataclass(frozen=True)
class OmniUsageRecord:
    """One job's permanent charge record -- the auditable source behind
    ``omni_balance.omnis_consumed`` and the per-file/per-folder usage stats
    (task §7). Presence of a record IS the charge; there is no separate
    reserved/committed state (see PostgresLicenseStore's docstring)."""

    job_id: str
    chunk_count: int
    image_count: int
    omnis_charged: int
    created_at: datetime


class LicenseStore(ABC):
    """Permanent Omni balance + usage ledger, keyed to this database (no
    user_id -- the database itself is the isolation boundary, same as
    chat_sessions)."""

    @abstractmethod
    def get_balance(self) -> OmniBalance:
        """Current balance: total ever redeemed vs. total ever spent."""

    @abstractmethod
    def redeem(self, license_id: str, omni_amount: int) -> OmniBalance:
        """Top up the balance by ``omni_amount``. Crediting is exactly-once
        per ``license_id`` -- the balance itself can never be double-counted
        no matter how many times this is called -- but only the FIRST call
        for a given ``license_id`` succeeds; every call after that raises
        ``LicenseAlreadyRedeemedError`` instead of silently returning the
        unchanged balance. A previously-redeemed key is a real "no" (reused,
        possibly by someone who isn't the original buyer, or shared/leaked),
        not a benign network retry indistinguishable from a first success --
        the caller must be able to tell the two apart. See task §9/§13.
        """

    @abstractmethod
    def ensure_reserved(
        self, job_id: str, chunk_count: int, image_count: int, omnis: int
    ) -> bool:
        """Charge ``omnis`` for ``job_id`` iff the balance can cover it,
        atomically with respect to concurrent callers (task §5/§12).

        Idempotent: a ``job_id`` already charged returns True immediately
        without touching the balance again -- this is what makes it safe to
        call from both EmbeddingWorker and StorageWorker unconditionally.
        Returns False (and charges nothing) when the remaining balance is
        insufficient.
        """

    @abstractmethod
    def refund(self, job_id: str) -> None:
        """Undo ``job_id``'s charge (if any): remove its usage record and
        give the Omnis back to the balance. Called when a job fails at a
        stage that will re-attempt (and thus re-charge) from scratch, so a
        failed attempt is never left holding a stale charge (task §6/§8).
        No-op if ``job_id`` was never charged.
        """

    @abstractmethod
    def get_usage_by_jobs(self, job_ids: list[str]) -> list[OmniUsageRecord]:
        """Batched usage lookup for a set of job_ids -- one query regardless
        of how many, matching /index/status's N+1-avoidance discipline
        (CLAUDE.md). Used to build per-folder/per-file Omni stats (task §7).
        """
