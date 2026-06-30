import json
import sqlite3
from datetime import datetime
from typing import List, Optional

from omnifile.modules.buffer.contracts.buffer import IBuffer


def _now() -> str:
    return datetime.utcnow().isoformat()


class SQLiteBase:
    """Shared connection helper."""

    def __init__(self, db_path: str):
        self.db_path = db_path

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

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


class JobsBuffer(IBuffer, SQLiteBase):
    """The single queue for all indexing jobs."""

    def __init__(self, db_path: str):
        super().__init__(db_path)
        self._execute("""
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_path TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL DEFAULT 'discovered',
                error_code TEXT,
                error_msg TEXT,
                retry_count INTEGER DEFAULT 0,
                retry_after TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        self._execute("CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status)")

    def save(self, record: dict) -> int:
        now = _now()
        cursor = self._execute(
            "INSERT INTO jobs (file_path, status, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (record["file_path"], record.get("status", "discovered"), now, now)
        )
        return cursor.lastrowid

    def claim_next(self, from_status: str, to_status: str) -> Optional[dict]:
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM jobs WHERE status = ? ORDER BY id ASC LIMIT 1",(from_status,)).fetchone()
            if row is None:
                conn.commit()
                return None

            now = _now()
            conn.execute(
                "UPDATE jobs SET status = ?, updated_at = ? WHERE id = ?",(to_status, now, row["id"]))
            conn.commit()
            return {**dict(row), "status": to_status, "updated_at": now}

    def update_status(self, record_id: int, status: str, **kwargs) -> None:
        fields = {"status": status, "updated_at": _now()}
        fields.update(kwargs)  # error_code, error_msg, retry_count, etc.
        columns = ", ".join(f"{k} = ?" for k in fields)
        self._execute(
            f"UPDATE jobs SET {columns} WHERE id = ?",
            (*fields.values(), record_id)
        )

    def get_by_job_id(self, job_id: int) -> List[dict]:
        row = self._fetchone("SELECT * FROM jobs WHERE id = ?", (job_id,))
        return [row] if row else []

    def delete_by_job_id(self, job_id: int) -> None:
        self._execute("DELETE FROM jobs WHERE id = ?", (job_id,))


class MetadataBuffer(IBuffer, SQLiteBase):
    """Buffer for basic and inferred file metadata."""

    def __init__(self, db_path: str):
        super().__init__(db_path)
        self._execute("""
            CREATE TABLE IF NOT EXISTS metadata_buffer (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL UNIQUE,
                path TEXT,
                name TEXT,
                extension TEXT,
                size_bytes INTEGER,
                created_at_file TEXT,
                last_modified TEXT,
                title TEXT,
                author TEXT,
                page_count INTEGER,
                language TEXT,
                summary TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)

    def save(self, record: dict) -> int:
        now = _now()
        cursor = self._execute(
            """INSERT INTO metadata_buffer 
               (job_id, path, name, extension, size_bytes, created_at_file, last_modified,
                title, author, page_count, language, summary, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (record["job_id"], record.get("path"), record.get("name"),
             record.get("extension"), record.get("size_bytes"),
             record.get("created_at_file"), record.get("last_modified"),
             record.get("title"), record.get("author"), record.get("page_count"),
             record.get("language"), record.get("summary"), now, now)
        )
        return cursor.lastrowid

    def claim_next(self, from_status: str, to_status: str) -> Optional[dict]:
        """Metadata has no queue. Always returns None."""
        return None

    def update_status(self, record_id: int, status: str, **kwargs) -> None:
        """Metadata has no status. Updates title/author/language/summary instead."""
        fields = {k: v for k, v in kwargs.items() if v is not None}
        if not fields:
            return
        fields["updated_at"] = _now()
        columns = ", ".join(f"{k} = ?" for k in fields)
        self._execute(
            f"UPDATE metadata_buffer SET {columns} WHERE id = ?",
            (*fields.values(), record_id)
        )

    def get_by_job_id(self, job_id: int) -> List[dict]:
        row = self._fetchone("SELECT * FROM metadata_buffer WHERE job_id = ?", (job_id,))
        return [row] if row else []

    def delete_by_job_id(self, job_id: int) -> None:
        self._execute("DELETE FROM metadata_buffer WHERE job_id = ?", (job_id,))


class ChunksBuffer(IBuffer, SQLiteBase):
    """Buffer for extracted text chunks."""

    def __init__(self, db_path: str):
        super().__init__(db_path)
        self._execute("""
            CREATE TABLE IF NOT EXISTS chunks_buffer (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL,
                chunk_index INTEGER NOT NULL,
                text TEXT NOT NULL,
                start_offset INTEGER,
                end_offset INTEGER,
                page_number INTEGER,
                section_title TEXT,
                paragraph_index INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        self._execute("CREATE INDEX IF NOT EXISTS idx_chunks_job ON chunks_buffer(job_id)")

    def save(self, record: dict) -> int:
        now = _now()
        cursor = self._execute(
            """INSERT INTO chunks_buffer 
               (job_id, chunk_index, text, start_offset, end_offset, 
                page_number, section_title, paragraph_index, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (record["job_id"], record["chunk_index"], record["text"],
             record.get("start_offset"), record.get("end_offset"),
             record.get("page_number"), record.get("section_title"),
             record.get("paragraph_index"), now)
        )
        return cursor.lastrowid

    def claim_next(self, from_status: str, to_status: str) -> Optional[dict]:
        """Chunks have no queue. Always returns None."""
        return None

    def update_status(self, record_id: int, status: str, **kwargs) -> None:
        """Chunks have no status. No-op."""
        pass

    def get_by_job_id(self, job_id: int) -> List[dict]:
        return self._fetchall(
            "SELECT * FROM chunks_buffer WHERE job_id = ? ORDER BY chunk_index ASC",
            (job_id,)
        )

    def delete_by_job_id(self, job_id: int) -> None:
        self._execute("DELETE FROM chunks_buffer WHERE job_id = ?", (job_id,))


class VectorBuffer(IBuffer, SQLiteBase):
    """Buffer for embedding vectors before permanent storage."""

    def __init__(self, db_path: str):
        super().__init__(db_path)
        self._execute("""
            CREATE TABLE IF NOT EXISTS vector_buffer (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL,
                chunk_id INTEGER NOT NULL,
                vector TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        self._execute("CREATE INDEX IF NOT EXISTS idx_vectors_job ON vector_buffer(job_id)")

    def save(self, record: dict) -> int:
        now = _now()
        cursor = self._execute(
            "INSERT INTO vector_buffer (job_id, chunk_id, vector, created_at) VALUES (?, ?, ?, ?)",
            (record["job_id"], record["chunk_id"], json.dumps(record["vector"]), now)
        )
        return cursor.lastrowid

    def claim_next(self, from_status: str, to_status: str) -> Optional[dict]:
        """Vectors have no queue. Always returns None."""
        return None

    def update_status(self, record_id: int, status: str, **kwargs) -> None:
        """Vectors have no status. No-op."""
        pass

    def get_by_job_id(self, job_id: int) -> List[dict]:
        rows = self._fetchall("SELECT * FROM vector_buffer WHERE job_id = ?", (job_id,))
        for row in rows:
            row["vector"] = json.loads(row["vector"])
        return rows

    def delete_by_job_id(self, job_id: int) -> None:
        self._execute("DELETE FROM vector_buffer WHERE job_id = ?", (job_id,))