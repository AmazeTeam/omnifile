import json
import sqlite3
from datetime import datetime, timezone
from typing import List, Optional

from omnifile.modules.buffer.contracts.buffer import IArtifactBuffer, IJobQueue
from omnifile.modules.config.buffers_init import ALL_TABLES
from omnifile.modules.config.schemas import JobStatus  # REVIEW FIX (#18)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SQLiteBase:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self):
        with self._conn() as conn:
            for sql in ALL_TABLES:
                conn.executescript(sql)
            conn.commit()

    def _execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._conn() as conn:
            cursor = conn.execute(sql, params)
            conn.commit()
            return cursor

    def _fetchone(self, sql: str, params: tuple = ()) -> Optional[dict]:
        with self._conn() as conn:
            row = conn.execute(sql, params).fetchone()
            return dict(row) if row else None

    def _fetchall(self, sql: str, params: tuple = ()) -> List[dict]:
        with self._conn() as conn:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]


class JobsBuffer(IJobQueue, SQLiteBase):
    """The single queue for all indexing jobs."""

    def __init__(self, db_path: str):
        SQLiteBase.__init__(self, db_path)

    def save(self, record: dict) -> str:
        now = _now()
        self._execute(
            """INSERT OR IGNORE INTO jobs (job_id, file_path, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?)""",
            # REVIEW FIX (#18): default to documented initial state (queued_extract)
            (record["job_id"], record["file_path"], record.get("status", JobStatus.QUEUED_EXTRACT.value), now, now))
        return record["job_id"]

    def claim_next(self, from_status: str, to_status: str) -> Optional[dict]:
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            # REVIEW FIX (#18): skip jobs whose retry_after is still in the future
            row = conn.execute("SELECT * FROM jobs WHERE status = ? AND (retry_after IS NULL OR retry_after <= ?) ORDER BY created_at ASC LIMIT 1",(from_status, _now())).fetchone()
            if row is None:
                conn.commit()
                return None
            now = _now()
            conn.execute("UPDATE jobs SET status = ?, updated_at = ? WHERE job_id = ?",(to_status, now, row["job_id"]))
            conn.commit()
            return {**dict(row), "status": to_status, "updated_at": now}

    def update_status(self, job_id: str, status: str, **kwargs) -> None:
        fields = {"status": status, "updated_at": _now()}
        fields.update(kwargs)
        columns = ", ".join(f"{k} = ?" for k in fields)
        self._execute(f"UPDATE jobs SET {columns} WHERE job_id = ?",(*fields.values(), job_id))

    def get_by_job_id(self, job_id: str) -> List[dict]:
        row = self._fetchone("SELECT * FROM jobs WHERE job_id = ?", (job_id,))
        return [row] if row else []

    def delete_by_job_id(self, job_id: str) -> None:
        self._execute("DELETE FROM jobs WHERE job_id = ?", (job_id,))

    def exists(self, file_path: str) -> bool:
        row = self._fetchone("SELECT 1 FROM jobs WHERE file_path = ? LIMIT 1", (file_path,))
        return row is not None

    def list_by_status(self, status: str) -> List[dict]:
        """Return all job records currently in ``status`` (oldest first).

        Used by the HousekeepingWorker to sweep 'done' / stuck '*-ing' / 'failed'
        jobs. The stage workers never scan by status -- they use claim_next --
        so this read-only helper lives outside the IJobQueue claim contract.
        """
        return self._fetchall(
            "SELECT * FROM jobs WHERE status = ? ORDER BY updated_at ASC", (status,)
        )

class MetadataBuffer(IArtifactBuffer, SQLiteBase):
    """Buffer for basic and inferred file metadata."""

    def __init__(self, db_path: str):
        SQLiteBase.__init__(self, db_path)

    def save(self, record: dict) -> str:
        now = _now()
        self._execute(
            """INSERT OR REPLACE INTO metadata_buffer 
               (job_id, path, name, extension, size_bytes, created_at_file, last_modified,
                title, author, page_count, language, summary, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (record["job_id"], record.get("path"), record.get("name"),
             record.get("extension"), record.get("size_bytes"),
             record.get("created_at_file"), record.get("last_modified"),
             record.get("title"), record.get("author"), record.get("page_count"),
             record.get("language"), record.get("summary"), now, now)
        )
        return record["job_id"]

    # REVIEW FIX (#17): drop unsupported claim_next; metadata updates are field writes, not status transitions
    def update_fields(self, job_id: str, **fields) -> None:
        fields = {k: v for k, v in fields.items() if v is not None}
        if not fields:
            return
        fields["updated_at"] = _now()
        columns = ", ".join(f"{k} = ?" for k in fields)
        self._execute(
            f"UPDATE metadata_buffer SET {columns} WHERE job_id = ?",
            (*fields.values(), job_id)
        )

    def get_by_job_id(self, job_id: str) -> List[dict]:
        row = self._fetchone("SELECT * FROM metadata_buffer WHERE job_id = ?", (job_id,))
        return [row] if row else []

    def delete_by_job_id(self, job_id: str) -> None:
        self._execute("DELETE FROM metadata_buffer WHERE job_id = ?", (job_id,))

class ChunksBuffer(IArtifactBuffer, SQLiteBase):
    """Buffer for extracted text chunks. PK is (job_id, chunk_index)."""

    def __init__(self, db_path: str):
        SQLiteBase.__init__(self, db_path)

    def save(self, record: dict) -> str:
        self._execute(
            """INSERT OR REPLACE INTO chunks_buffer 
               (job_id, chunk_index, text, start_offset, end_offset, 
                page_number, section_title, paragraph_index, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (record["job_id"], record["chunk_index"], record["text"],
             record.get("start_offset"), record.get("end_offset"),
             record.get("page_number"), record.get("section_title"),
             record.get("paragraph_index"), _now())
        )
        return record["job_id"]

    def get_by_job_id(self, job_id: str) -> List[dict]:
        return self._fetchall(
            "SELECT * FROM chunks_buffer WHERE job_id = ? ORDER BY chunk_index ASC",
            (job_id,)
        )

    def delete_by_job_id(self, job_id: str) -> None:
        self._execute("DELETE FROM chunks_buffer WHERE job_id = ?", (job_id,))

class VectorBuffer(IArtifactBuffer, SQLiteBase):
    """Buffer for embedding vectors. PK is (job_id, chunk_index)."""

    def __init__(self, db_path: str):
        SQLiteBase.__init__(self, db_path)

    def save(self, record: dict) -> str:
        self._execute(
            "INSERT OR REPLACE INTO vector_buffer (job_id, chunk_index, vector, created_at) VALUES (?, ?, ?, ?)",
            (record["job_id"], record["chunk_index"], json.dumps(record["vector"]), _now())
        )
        return record["job_id"]

    def get_by_job_id(self, job_id: str) -> List[dict]:
        rows = self._fetchall(
            "SELECT * FROM vector_buffer WHERE job_id = ? ORDER BY chunk_index ASC",
            (job_id,)
        )
        for row in rows:
            row["vector"] = json.loads(row["vector"])
        return rows

    def delete_by_job_id(self, job_id: str) -> None:
        self._execute("DELETE FROM vector_buffer WHERE job_id = ?", (job_id,))

