import json
import sqlite3
from datetime import datetime, timezone
from typing import List, Optional

from omnifile.modules.buffer.contracts.buffer import (
    IArtifactBuffer,
    IImageJobQueue,
    IJobQueue,
)
from omnifile.modules.shared.buffers_init import ALL_TABLES
from omnifile.modules.shared.schemas import JobStatus  # REVIEW FIX (#18)

# Statuses a job is still moving through the pipeline (not yet DONE/FAILED). Used
# by has_active_jobs() so the engine can tell when a run has fully drained.
_ACTIVE_STATUSES = (
    JobStatus.QUEUED_EXTRACT.value,
    JobStatus.EXTRACTING.value,
    JobStatus.QUEUED_ANALYZE_IMAGE.value,
    JobStatus.ANALYZING_IMAGE.value,
    JobStatus.QUEUED_EMBED.value,
    JobStatus.EMBEDDING.value,
    JobStatus.QUEUED_STORE.value,
    JobStatus.STORING.value,
)

# How long a blocked SQLite writer waits for the lock before raising
# "database is locked". Needed now that multiple worker threads write the shared
# buffers file concurrently (real, not round-robin, concurrency).
_BUSY_TIMEOUT_MS = 30_000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SQLiteBase:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=_BUSY_TIMEOUT_MS / 1000)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        # Block (up to the timeout) instead of failing immediately when another
        # thread holds the write lock; concurrent stage workers all write here.
        conn.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS}")
        # Skip the fsync on every commit. Unlike journal_mode (persisted in the
        # file header), synchronous is per-connection and resets to FULL each
        # time, so it has to be set here. With WAL, NORMAL still cannot corrupt
        # the database and stays durable across application crashes; only an OS
        # crash / power loss can drop the most recent commits. That is the right
        # trade for transient work state -- the permanent record lives in
        # PostgreSQL + FAISS, and housekeeping re-drives interrupted jobs.
        conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    def _init_db(self):
        with self._conn() as conn:
            # WAL lets readers proceed while one writer holds the lock, which is
            # what the concurrent stage-worker threads need. It is a persistent,
            # database-level setting, so applying it once on init is enough.
            conn.execute("PRAGMA journal_mode = WAL")
            for sql in ALL_TABLES:
                conn.executescript(sql)
            conn.commit()

    def _execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._conn() as conn:
            cursor = conn.execute(sql, params)
            conn.commit()
            return cursor

    def _executemany(self, sql: str, seq_of_params: List[tuple]) -> None:
        """Write many rows in ONE transaction (one lock acquisition, one commit)."""
        if not seq_of_params:
            return
        with self._conn() as conn:
            conn.executemany(sql, seq_of_params)
            conn.commit()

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

    def has_active_jobs(self) -> bool:
        """True while any job is still mid-pipeline (a queued_* or *-ing state).

        The TextIndexingEngine polls this to decide when a run has drained: once
        discovery has finished AND no job is active, every file has reached a
        terminal state (done/failed). DONE and FAILED are intentionally excluded
        so a run does not block forever on files that legitimately failed.
        """
        placeholders = ", ".join("?" for _ in _ACTIVE_STATUSES)
        row = self._fetchone(
            f"SELECT 1 FROM jobs WHERE status IN ({placeholders}) LIMIT 1",
            _ACTIVE_STATUSES,
        )
        return row is not None

    def status_counts(self) -> dict:
        """Return a {status: count} snapshot across all jobs (for status()/monitoring)."""
        rows = self._fetchall(
            "SELECT status, COUNT(*) AS n FROM jobs GROUP BY status"
        )
        return {row["status"]: row["n"] for row in rows}


class ExtractedImagesQueue(IImageJobQueue, SQLiteBase):
    """Queue for images extracted from documents. Many rows can share one
    parent job_id; PK is the image's own id.

    Scaffolding: nothing currently writes to this table -- the extraction
    stage does not yet emit embedded-image rows. See
    modules/image_analysis/application/image_worker.py.
    """

    def __init__(self, db_path: str):
        SQLiteBase.__init__(self, db_path)

    def save(self, record: dict) -> str:
        now = _now()
        self._execute(
            """INSERT OR IGNORE INTO extracted_images
               (image_id, job_id, image_path, page_number, image_index,
                bbox_x0, bbox_y0, bbox_x1, bbox_y1, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (record["image_id"], record["job_id"], record["image_path"],
             record.get("page_number"), record.get("image_index"),
             *(record.get("bounding_box") or (None, None, None, None)),
             record.get("status", JobStatus.QUEUED_ANALYZE_IMAGE.value), now, now),
        )
        return record["image_id"]

    def claim_next(self, from_status: str, to_status: str) -> Optional[dict]:
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM extracted_images WHERE status = ? AND (retry_after IS NULL OR retry_after <= ?) ORDER BY created_at ASC LIMIT 1",
                (from_status, _now()),
            ).fetchone()
            if row is None:
                conn.commit()
                return None
            now = _now()
            conn.execute(
                "UPDATE extracted_images SET status = ?, updated_at = ? WHERE image_id = ?",
                (to_status, now, row["image_id"]),
            )
            conn.commit()
            return {**dict(row), "status": to_status, "updated_at": now}

    def update_status(self, image_id: str, status: str, **kwargs) -> None:
        fields = {"status": status, "updated_at": _now()}
        fields.update(kwargs)
        columns = ", ".join(f"{k} = ?" for k in fields)
        self._execute(
            f"UPDATE extracted_images SET {columns} WHERE image_id = ?",
            (*fields.values(), image_id),
        )

    def get_by_job_id(self, job_id: str) -> List[dict]:
        return self._fetchall(
            "SELECT * FROM extracted_images WHERE job_id = ? ORDER BY image_index ASC",
            (job_id,),
        )

    def delete_by_job_id(self, job_id: str) -> None:
        self._execute("DELETE FROM extracted_images WHERE job_id = ?", (job_id,))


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

    _INSERT_SQL = """INSERT OR REPLACE INTO chunks_buffer
               (job_id, chunk_index, text, start_offset, end_offset,
                page_number, section_title, paragraph_index, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"""

    @staticmethod
    def _row(record: dict) -> tuple:
        return (record["job_id"], record["chunk_index"], record["text"],
                record.get("start_offset"), record.get("end_offset"),
                record.get("page_number"), record.get("section_title"),
                record.get("paragraph_index"), _now())

    def save(self, record: dict) -> str:
        self._execute(self._INSERT_SQL, self._row(record))
        return record["job_id"]

    def save_many(self, records: List[dict]) -> None:
        """All chunks of a job in one transaction instead of one per chunk."""
        self._executemany(self._INSERT_SQL, [self._row(r) for r in records])

    def get_by_job_id(self, job_id: str) -> List[dict]:
        return self._fetchall(
            "SELECT * FROM chunks_buffer WHERE job_id = ? ORDER BY chunk_index ASC",
            (job_id,)
        )

    def delete_by_job_id(self, job_id: str) -> None:
        self._execute("DELETE FROM chunks_buffer WHERE job_id = ?", (job_id,))

class ImageAnalysisBuffer(IArtifactBuffer, SQLiteBase):
    """Buffer for image analysis results. PK is (job_id, image_index).

    Scaffolding: nothing currently writes to this table -- see
    modules/image_analysis/application/image_worker.py.
    """

    def __init__(self, db_path: str):
        SQLiteBase.__init__(self, db_path)

    _INSERT_SQL = """INSERT OR REPLACE INTO image_analysis_buffer
               (job_id, image_index, image_path, parent_document, page_number,
                bbox_x0, bbox_y0, bbox_x1, bbox_y1, image_type, caption,
                ocr_text, detected_objects, scene, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""

    @staticmethod
    def _row(record: dict) -> tuple:
        bbox = record.get("bounding_box") or (None, None, None, None)
        return (record["job_id"], record["image_index"], record["image_path"],
                record.get("parent_document"), record.get("page_number"),
                *bbox, record.get("image_type"), record.get("caption"),
                record.get("ocr_text"), json.dumps(record.get("detected_objects") or []),
                record.get("scene"), _now())

    def save(self, record: dict) -> str:
        self._execute(self._INSERT_SQL, self._row(record))
        return record["job_id"]

    def save_many(self, records: List[dict]) -> None:
        self._executemany(self._INSERT_SQL, [self._row(r) for r in records])

    def get_by_job_id(self, job_id: str) -> List[dict]:
        rows = self._fetchall(
            "SELECT * FROM image_analysis_buffer WHERE job_id = ? ORDER BY image_index ASC",
            (job_id,),
        )
        for row in rows:
            row["detected_objects"] = json.loads(row["detected_objects"])
        return rows

    def delete_by_job_id(self, job_id: str) -> None:
        self._execute("DELETE FROM image_analysis_buffer WHERE job_id = ?", (job_id,))

class VectorBuffer(IArtifactBuffer, SQLiteBase):
    """Buffer for embedding vectors. PK is (job_id, chunk_index)."""

    def __init__(self, db_path: str):
        SQLiteBase.__init__(self, db_path)

    _INSERT_SQL = (
        "INSERT OR REPLACE INTO vector_buffer (job_id, chunk_index, vector, created_at) "
        "VALUES (?, ?, ?, ?)"
    )

    @staticmethod
    def _row(record: dict) -> tuple:
        return (record["job_id"], record["chunk_index"],
                json.dumps(record["vector"]), _now())

    def save(self, record: dict) -> str:
        self._execute(self._INSERT_SQL, self._row(record))
        return record["job_id"]

    def save_many(self, records: List[dict]) -> None:
        """A whole embed batch in one transaction instead of one per vector."""
        self._executemany(self._INSERT_SQL, [self._row(r) for r in records])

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

