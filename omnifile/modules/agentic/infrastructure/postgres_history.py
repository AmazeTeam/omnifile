"""PostgreSQL adapter for IOperationHistory.

Uses the same pool and the same create-on-connect pattern as every other store
in this codebase (see modules/shared/postgres_init.py) rather than introducing
a migration mechanism for two tables.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

from omnifile.modules.agentic.contracts.operation_history import IOperationHistory
from omnifile.modules.agentic.domain.entities import Move
from omnifile.modules.shared.db_pool import get_pool
from omnifile.modules.shared.postgres_init import (
    ORGANIZATION_OPERATIONS_TABLE,
    ORGANIZATION_RUNS_TABLE,
)

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class PostgresOperationHistory(IOperationHistory):
    """Durable organization history in the same database as everything else."""

    def __init__(self, database_url: str) -> None:
        self._pool = get_pool(database_url)
        self._schema_ready = False

    def _connect(self):
        return self._pool.connection()

    def _ensure_schema(self) -> None:
        """Create the two tables, once, on first actual use.

        Deliberately NOT done in ``__init__``. Every other store here can
        connect eagerly because nothing builds one unless it is about to be
        used; this one is built by the agent factory on every organization
        agent, including in tests and on machines with no database reachable.
        An eager connect there costs a full pool timeout (30s) per agent before
        failing over to "no history" -- turning an optional nicety into the
        slowest step in the run. Planning never touches history at all, so the
        cost is now paid only by a run that actually moved something.
        """
        if self._schema_ready:
            return
        with self._connect() as conn:
            conn.execute(ORGANIZATION_RUNS_TABLE)
            conn.execute(ORGANIZATION_OPERATIONS_TABLE)
            conn.commit()
        self._schema_ready = True

    def record_run(self, run_id: str, root_path: str, moves: list[Move]) -> None:
        if not moves:
            return
        self._ensure_schema()
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO organization_runs (run_id, root_path, created_at, status) "
                "VALUES (%s, %s, %s, 'applied') ON CONFLICT (run_id) DO NOTHING",
                (run_id, str(root_path), now),
            )
            with conn.cursor() as cur:
                # One executemany rather than a statement per move: a 2000-file
                # run would otherwise be 2000 round trips at the exact moment
                # the user is waiting to see the result.
                cur.executemany(
                    "INSERT INTO organization_operations "
                    "(run_id, job_id, old_path, new_path, category, confidence, "
                    " created_at, status) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, 'done')",
                    [
                        (run_id, m.job_id, str(m.src), str(m.dst), m.category,
                         m.confidence, now)
                        for m in moves
                    ],
                )
            conn.commit()
        logger.info("Recorded organization run %s (%d operation(s))", run_id, len(moves))

    def get_run(self, run_id: str) -> list[Move]:
        self._ensure_schema()
        with self._connect() as conn:
            status_row = conn.execute(
                "SELECT status FROM organization_runs WHERE run_id = %s", (run_id,)
            ).fetchone()
            if status_row is None or status_row["status"] != "applied":
                return []
            rows = conn.execute(
                "SELECT job_id, old_path, new_path, category, confidence "
                "FROM organization_operations WHERE run_id = %s AND status = 'done' "
                "ORDER BY operation_id",
                (run_id,),
            ).fetchall()
        # Rebuilt in the forward direction (old -> new), exactly as recorded.
        # Reversing is the caller's job, so this stays a factual log of what
        # happened rather than a pre-cooked instruction to undo it.
        return [
            Move(
                src=Path(row["old_path"]), dst=Path(row["new_path"]),
                reason="organization", status="done", job_id=row["job_id"],
                category=row["category"], confidence=row["confidence"] or "high",
            )
            for row in rows
        ]

    def mark_undone(self, run_id: str) -> None:
        self._ensure_schema()
        with self._connect() as conn:
            conn.execute(
                "UPDATE organization_runs SET status = 'undone' WHERE run_id = %s",
                (run_id,),
            )
            conn.commit()

    def recent_runs(self, root_path: str, limit: int = 10) -> list[dict]:
        self._ensure_schema()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT r.run_id, r.root_path, r.created_at, r.status, "
                "       COUNT(o.operation_id) AS operations "
                "FROM organization_runs r "
                "LEFT JOIN organization_operations o ON o.run_id = r.run_id "
                "WHERE r.root_path = %s "
                "GROUP BY r.run_id, r.root_path, r.created_at, r.status "
                "ORDER BY r.created_at DESC LIMIT %s",
                (str(root_path), limit),
            ).fetchall()
        return [
            {
                "runId": row["run_id"],
                "rootPath": row["root_path"],
                "createdAt": row["created_at"].isoformat(),
                "status": row["status"],
                "operations": int(row["operations"]),
            }
            for row in rows
        ]
