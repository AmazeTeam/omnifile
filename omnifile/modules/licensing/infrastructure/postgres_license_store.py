"""
PostgreSQL adapter for the Omni balance + usage ledger.

Purpose:
    Implements LicenseStore against a single running-balance row
    (``omni_balance`` id='singleton') plus an append-only usage ledger
    (``omni_usage``) and a redemption-idempotency table
    (``license_redemptions``). See modules/shared/postgres_init.py for the
    DDL and modules/licensing/contracts/license_store.py for why the shape
    is "one balance, topped up, never expires" rather than per-license
    records.

Concurrency:
    ``ensure_reserved`` uses the same idiom as
    buffer.infrastructure.buffer.JobsBuffer.release_parent_if_ready: a single
    guarded ``UPDATE ... WHERE <precondition> RETURNING``, checked via
    ``cur.rowcount``. Two callers racing to reserve serialize naturally on
    Postgres's row lock for the ``omni_balance`` row -- no explicit
    ``SELECT ... FOR UPDATE`` or advisory lock needed, matching the only
    other precedent for this kind of check in the codebase.

Depends on: modules/shared/db_pool.py (shared connection pool),
    modules/shared/postgres_init.py (DDL).
Called by: text_indexing stage workers (via the LicenseStore port), the
    licensing API routes (via activation_service).
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

from omnifile.modules.licensing.contracts.license_store import (
    LicenseAlreadyRedeemedError,
    LicenseStore,
    OmniBalance,
    OmniUsageRecord,
)
from omnifile.modules.shared.db_pool import get_pool
from omnifile.modules.shared.postgres_init import (
    LICENSE_REDEMPTIONS_TABLE,
    OMNI_BALANCE_SEED,
    OMNI_BALANCE_TABLE,
    OMNI_USAGE_TABLE,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class PostgresLicenseStore(LicenseStore):
    """PostgreSQL adapter for the Omni balance + usage ledger."""

    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = database_url or os.environ["METADATA_DATABASE_URL"]
        self._pool = get_pool(self.database_url)
        self._ensure_schema()

    def _conn(self):
        return self._pool.connection()

    def _ensure_schema(self) -> None:
        with self._conn() as conn:
            conn.execute(OMNI_BALANCE_TABLE)
            conn.execute(OMNI_BALANCE_SEED)
            conn.execute(LICENSE_REDEMPTIONS_TABLE)
            conn.execute(OMNI_USAGE_TABLE)
            conn.commit()

    def get_balance(self) -> OmniBalance:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT omni_limit, omnis_consumed FROM omni_balance WHERE id = 'singleton'"
            ).fetchone()
        if row is None:  # pragma: no cover - seeded at schema-init time
            return OmniBalance(omni_limit=0, omnis_consumed=0)
        return OmniBalance(
            omni_limit=row["omni_limit"], omnis_consumed=row["omnis_consumed"]
        )

    def redeem(self, license_id: str, omni_amount: int) -> OmniBalance:
        """Top up the balance. Raises ``LicenseAlreadyRedeemedError`` if
        ``license_id`` was redeemed before -- the INSERT into
        ``license_redemptions`` never happened, so there is nothing to roll
        back; the caller just needs telling "no" instead of a silent,
        indistinguishable success.

        The top-up itself is an UPSERT, not a plain UPDATE: _ensure_schema's
        OMNI_BALANCE_SEED only runs at construction time (this store is a
        long-lived singleton, built once in apps/api/main.py's lifespan), so
        if the singleton row is ever missing when this actually runs --
        confirmed live, after something had deleted every row from
        omni_balance out from under an already-running backend -- a plain
        `UPDATE ... WHERE id = 'singleton'` matches nothing, and the SELECT
        right after it then finds no row either, crashing this with a bare
        `NoneType` subscript error instead of a real balance. The UPSERT
        recreates the row if needed and always leaves one behind for the
        SELECT to find.
        """
        now = _utc_now()
        with self._conn() as conn:
            redeemed = conn.execute(
                """INSERT INTO license_redemptions (license_id, omni_amount, redeemed_at)
                   VALUES (%s, %s, %s)
                   ON CONFLICT (license_id) DO NOTHING
                   RETURNING license_id""",
                (license_id, omni_amount, now),
            ).fetchone()
            if redeemed is None:
                # Someone already redeemed this exact license_id -- nothing
                # to roll back (the INSERT never happened), just tell the
                # caller "no" instead of a silent, indistinguishable success.
                conn.commit()
                raise LicenseAlreadyRedeemedError(license_id)

            conn.execute(
                """INSERT INTO omni_balance (id, omni_limit, omnis_consumed, updated_at)
                   VALUES ('singleton', %(amount)s, 0, %(now)s)
                   ON CONFLICT (id) DO UPDATE SET
                       omni_limit = omni_balance.omni_limit + %(amount)s,
                       updated_at = %(now)s""",
                {"amount": omni_amount, "now": now},
            )
            row = conn.execute(
                "SELECT omni_limit, omnis_consumed FROM omni_balance WHERE id = 'singleton'"
            ).fetchone()
            conn.commit()
        return OmniBalance(omni_limit=row["omni_limit"], omnis_consumed=row["omnis_consumed"])

    def ensure_reserved(
        self, job_id: str, chunk_count: int, image_count: int, omnis: int
    ) -> bool:
        with self._conn() as conn:
            existing = conn.execute(
                "SELECT 1 FROM omni_usage WHERE job_id = %s", (job_id,)
            ).fetchone()
            if existing is not None:
                # Already charged (a prior attempt reserved and was never
                # refunded) -- idempotent no-op, this is what makes it safe
                # for both EmbeddingWorker and StorageWorker to call
                # unconditionally.
                conn.commit()
                return True

            now = _utc_now()
            cur = conn.execute(
                """UPDATE omni_balance SET omnis_consumed = omnis_consumed + %(cost)s,
                       updated_at = %(now)s
                   WHERE id = 'singleton' AND omni_limit - omnis_consumed >= %(cost)s
                   RETURNING id""",
                {"cost": omnis, "now": now},
            )
            reserved = cur.fetchone() is not None
            if reserved:
                conn.execute(
                    """INSERT INTO omni_usage
                       (job_id, chunk_count, image_count, omnis_charged, created_at)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (job_id, chunk_count, image_count, omnis, now),
                )
            conn.commit()
            return reserved

    def refund(self, job_id: str) -> None:
        with self._conn() as conn:
            row = conn.execute(
                "DELETE FROM omni_usage WHERE job_id = %s RETURNING omnis_charged",
                (job_id,),
            ).fetchone()
            if row is not None:
                conn.execute(
                    """UPDATE omni_balance SET omnis_consumed = omnis_consumed - %s, updated_at = %s
                       WHERE id = 'singleton'""",
                    (row["omnis_charged"], _utc_now()),
                )
            conn.commit()

    def get_usage_by_jobs(self, job_ids: list[str]) -> list[OmniUsageRecord]:
        if not job_ids:
            return []
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT job_id, chunk_count, image_count, omnis_charged, created_at
                   FROM omni_usage WHERE job_id = ANY(%s)""",
                (list(job_ids),),
            ).fetchall()
        return [
            OmniUsageRecord(
                job_id=row["job_id"],
                chunk_count=row["chunk_count"],
                image_count=row["image_count"],
                omnis_charged=row["omnis_charged"],
                created_at=row["created_at"],
            )
            for row in rows
        ]
