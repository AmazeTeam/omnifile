"""SQLite-backed buffers for the text_indexing pipeline.

The buffer layer keeps the pipeline lightweight:
- JobsBuffer stores discoverer jobs.
- MetadataBuffer stores file metadata records.
- ChunksBuffer stores extracted text chunks.
- VectorBuffer stores embeddings for chunks.

Each buffer shares the same SQLite database and exposes a small API:
push(), pop_pending(), update_status(), delete(), get_by_job_id().
"""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import asdict, is_dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

DEFAULT_DB_NAME = "buffers.sqlite3"


def _utc_now() -> str:
    return datetime.utcnow().isoformat(timespec="seconds")


def _serialize(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if is_dataclass(value):
        return {key: _serialize(item) for key, item in asdict(value).items()}
    if isinstance(value, dict):
        return {key: _serialize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize(item) for item in value]
    return value


def _to_payload(data: Dict[str, Any]) -> str:
    return json.dumps({key: _serialize(value) for key, value in data.items()}, ensure_ascii=True)


def _from_payload(payload: Optional[str]) -> Dict[str, Any]:
    if not payload:
        return {}
    return json.loads(payload)


class SQLiteBuffer:
    """Small helper around a shared SQLite database."""

    table_name: str = ""
    create_table_sql: str = ""

    def __init__(self, db_path: Optional[str | Path] = None):
        self.db_path = str(db_path or os.getenv("OMNIFILE_BUFFER_DB", DEFAULT_DB_NAME))
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _init_db(self) -> None:
        with self._connect() as connection:
            connection.execute(self.create_table_sql)

    def _row_to_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        data = dict(row)
        payload = _from_payload(data.pop("payload", None))
        data.update(payload)
        return data

    def _execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._connect() as connection:
            cursor = connection.execute(sql, tuple(params))
            connection.commit()
            return cursor

    def _fetchone(self, sql: str, params: Iterable[Any] = ()) -> Optional[Dict[str, Any]]:
        with self._connect() as connection:
            cursor = connection.execute(sql, tuple(params))
            row = cursor.fetchone()
            return self._row_to_dict(row) if row else None

    def _fetchall(self, sql: str, params: Iterable[Any] = ()) -> List[Dict[str, Any]]:
        with self._connect() as connection:
            cursor = connection.execute(sql, tuple(params))
            return [self._row_to_dict(row) for row in cursor.fetchall()]

    def delete(self, record_id: int | str) -> None:
        self._execute(f"DELETE FROM {self.table_name} WHERE id = ?", (record_id,))

    def get(self, record_id: int | str) -> Optional[Dict[str, Any]]:
        return self._fetchone(f"SELECT * FROM {self.table_name} WHERE id = ?", (record_id,))

    def update(self, record_id: int | str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = _utc_now()
        assignments = ", ".join(f"{column} = ?" for column in fields)
        values = list(fields.values()) + [record_id]
        self._execute(
            f"UPDATE {self.table_name} SET {assignments} WHERE id = ?",
            values,
        )

    def list(self, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        sql = f"SELECT * FROM {self.table_name} ORDER BY id ASC"
        params: List[Any] = []
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        return self._fetchall(sql, params)

    def update_status(self, record_id: int | str, status: str) -> None:
        self._execute(
            f"UPDATE {self.table_name} SET status = ?, updated_at = ? WHERE id = ?",
            (status, _utc_now(), record_id),
        )

    def _push_record(self, record: Dict[str, Any]) -> int:
        columns = ", ".join(record.keys())
        placeholders = ", ".join(["?"] * len(record))
        cursor = self._execute(
            f"INSERT INTO {self.table_name} ({columns}) VALUES ({placeholders})",
            record.values(),
        )
        return int(cursor.lastrowid)

    def _claim_next(self, where_status: str = "pending", claimed_status: str = "processing") -> Optional[Dict[str, Any]]:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                f"SELECT * FROM {self.table_name} WHERE status = ? ORDER BY id ASC LIMIT 1",
                (where_status,),
            ).fetchone()
            if row is None:
                connection.commit()
                return None
            now = _utc_now()
            connection.execute(
                f"UPDATE {self.table_name} SET status = ?, updated_at = ? WHERE id = ?",
                (claimed_status, now, row["id"]),
            )
            connection.commit()
            result = self._row_to_dict(row)
            result["status"] = claimed_status
            result["updated_at"] = now
            return result


class JobsBuffer(SQLiteBuffer):
    table_name = "jobs_buffer"
    create_table_sql = """
    CREATE TABLE IF NOT EXISTS jobs_buffer (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id TEXT UNIQUE,
        source_path TEXT,
        status TEXT NOT NULL DEFAULT 'pending',
        payload TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """

    def push(self, job: Any) -> int:
        data = job if isinstance(job, dict) else _serialize(job)
        if not isinstance(data, dict):
            data = {"payload": data}
        now = _utc_now()
        record = {
            "job_id": data.get("job_id") or data.get("id") or data.get("path") or now,
            "source_path": data.get("source_path") or data.get("path"),
            "status": data.get("status", "pending"),
            "payload": _to_payload(data),
            "created_at": data.get("created_at", now),
            "updated_at": data.get("updated_at", now),
        }
        return self._push_record(record)

    def pop_pending(self) -> Optional[Dict[str, Any]]:
        return self._claim_next("pending", "processing")

    def get_by_job_id(self, job_id: str) -> Optional[Dict[str, Any]]:
        return self._fetchone(f"SELECT * FROM {self.table_name} WHERE job_id = ?", (job_id,))


class MetadataBuffer(SQLiteBuffer):
    table_name = "metadata_buffer"
    create_table_sql = """
    CREATE TABLE IF NOT EXISTS metadata_buffer (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id TEXT NOT NULL,
        path TEXT,
        name TEXT,
        extension TEXT,
        size_bytes INTEGER,
        created_at_file TEXT,
        last_modified TEXT,
        status TEXT NOT NULL DEFAULT 'pending',
        payload TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """

    def push(self, metadata: Any) -> int:
        data = metadata if isinstance(metadata, dict) else _serialize(metadata)
        if not isinstance(data, dict):
            data = {"payload": data}
        now = _utc_now()
        job_id = data.get("job_id") or data.get("job") or data.get("source_job_id") or data.get("path") or now
        record = {
            "job_id": str(job_id),
            "path": data.get("path"),
            "name": data.get("name"),
            "extension": data.get("extension"),
            "size_bytes": data.get("size_bytes"),
            "created_at_file": data.get("created_at") or data.get("created_at_file"),
            "last_modified": data.get("last_modified"),
            "status": data.get("status", "pending"),
            "payload": _to_payload(data),
            "created_at": data.get("created_at_db", now),
            "updated_at": data.get("updated_at", now),
        }
        return self._push_record(record)

    def pop_pending(self) -> Optional[Dict[str, Any]]:
        return self._claim_next("pending", "processing")

    def get_by_job_id(self, job_id: str) -> List[Dict[str, Any]]:
        return self._fetchall(f"SELECT * FROM {self.table_name} WHERE job_id = ? ORDER BY id ASC", (job_id,))


class ChunksBuffer(SQLiteBuffer):
    table_name = "chunks_buffer"
    create_table_sql = """
    CREATE TABLE IF NOT EXISTS chunks_buffer (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id TEXT NOT NULL,
        metadata_id INTEGER,
        chunk_index INTEGER,
        content TEXT,
        status TEXT NOT NULL DEFAULT 'pending',
        payload TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """

    def push(self, chunk: Any) -> int:
        data = chunk if isinstance(chunk, dict) else _serialize(chunk)
        if not isinstance(data, dict):
            data = {"payload": data}
        now = _utc_now()
        record = {
            "job_id": str(data.get("job_id") or data.get("job") or now),
            "metadata_id": data.get("metadata_id"),
            "chunk_index": data.get("chunk_index"),
            "content": data.get("content") or data.get("text") or data.get("chunk"),
            "status": data.get("status", "pending"),
            "payload": _to_payload(data),
            "created_at": data.get("created_at", now),
            "updated_at": data.get("updated_at", now),
        }
        return self._push_record(record)

    def pop_pending(self) -> Optional[Dict[str, Any]]:
        return self._claim_next("pending", "processing")

    def get_by_job_id(self, job_id: str) -> List[Dict[str, Any]]:
        return self._fetchall(f"SELECT * FROM {self.table_name} WHERE job_id = ? ORDER BY chunk_index, id", (job_id,))


class VectorBuffer(SQLiteBuffer):
    table_name = "vector_buffer"
    create_table_sql = """
    CREATE TABLE IF NOT EXISTS vector_buffer (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id TEXT NOT NULL,
        chunk_id INTEGER,
        model TEXT,
        vector TEXT,
        status TEXT NOT NULL DEFAULT 'pending',
        payload TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """

    def push(self, vector: Any) -> int:
        data = vector if isinstance(vector, dict) else _serialize(vector)
        if not isinstance(data, dict):
            data = {"payload": data}
        now = _utc_now()
        record = {
            "job_id": str(data.get("job_id") or data.get("job") or now),
            "chunk_id": data.get("chunk_id"),
            "model": data.get("model"),
            "vector": json.dumps(_serialize(data.get("vector")), ensure_ascii=True) if "vector" in data else data.get("embedding"),
            "status": data.get("status", "pending"),
            "payload": _to_payload(data),
            "created_at": data.get("created_at", now),
            "updated_at": data.get("updated_at", now),
        }
        return self._push_record(record)

    def pop_pending(self) -> Optional[Dict[str, Any]]:
        return self._claim_next("pending", "processing")

    def get_by_job_id(self, job_id: str) -> List[Dict[str, Any]]:
        return self._fetchall(f"SELECT * FROM {self.table_name} WHERE job_id = ? ORDER BY id ASC", (job_id,))




if __name__ == "__main__":
    import os

    # -----------------------------------------------------
    # Clean up old database (optional)
    # -----------------------------------------------------
    DB_NAME = "test_buffers.sqlite3"

    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)

    print("=" * 70)
    print("Creating Buffers")
    print("=" * 70)

    jobs = JobsBuffer(DB_NAME)
    metadata = MetadataBuffer(DB_NAME)
    chunks = ChunksBuffer(DB_NAME)
    vectors = VectorBuffer(DB_NAME)

    # =====================================================
    # JOB BUFFER
    # =====================================================

    print("\nTESTING JobsBuffer")
    print("-" * 50)

    job1 = {
        "job_id": "job001",
        "source_path": "documents/report.pdf"
    }

    job2 = {
        "job_id": "job002",
        "source_path": "documents/book.pdf"
    }

    id1 = jobs.push(job1)
    id2 = jobs.push(job2)

    print("Inserted IDs:", id1, id2)

    print("\nList Jobs")
    print(jobs.list())

    print("\nGet by ID")
    print(jobs.get(id1))

    print("\nGet by job_id")
    print(jobs.get_by_job_id("job001"))

    print("\nClaim Pending Job")
    claimed = jobs.pop_pending()
    print(claimed)

    print("\nUpdate Status")
    jobs.update_status(id2, "finished")
    print(jobs.get(id2))

    print("\nUpdate Fields")
    jobs.update(id2, source_path="documents/new.pdf")
    print(jobs.get(id2))

    print("\nDelete Job")
    jobs.delete(id2)
    print(jobs.list())

    # =====================================================
    # METADATA BUFFER
    # =====================================================

    print("\n\nTESTING MetadataBuffer")
    print("-" * 50)

    meta = {
        "job_id": "job001",
        "path": "documents/report.pdf",
        "name": "report.pdf",
        "extension": ".pdf",
        "size_bytes": 250000
    }

    meta_id = metadata.push(meta)

    print("Inserted Metadata:", meta_id)

    print("\nList Metadata")
    print(metadata.list())

    print("\nGet Metadata")
    print(metadata.get(meta_id))

    print("\nGet by Job ID")
    print(metadata.get_by_job_id("job001"))

    print("\nClaim Pending Metadata")
    print(metadata.pop_pending())

    metadata.update(meta_id, name="new_report.pdf")
    print("\nAfter Update")
    print(metadata.get(meta_id))

    metadata.delete(meta_id)
    print("\nAfter Delete")
    print(metadata.list())

    # =====================================================
    # CHUNKS BUFFER
    # =====================================================

    print("\n\nTESTING ChunksBuffer")
    print("-" * 50)

    for i in range(3):
        chunks.push({
            "job_id": "job001",
            "metadata_id": 1,
            "chunk_index": i,
            "content": f"This is chunk {i}"
        })

    print("\nAll Chunks")
    print(chunks.list())

    print("\nChunks by Job")
    print(chunks.get_by_job_id("job001"))

    print("\nClaim Chunk")
    print(chunks.pop_pending())

    chunk = chunks.list(limit=1)[0]

    chunks.update(chunk["id"], content="Updated chunk")

    print("\nUpdated Chunk")
    print(chunks.get(chunk["id"]))

    chunks.delete(chunk["id"])

    print("\nRemaining Chunks")
    print(chunks.list())

    # =====================================================
    # VECTOR BUFFER
    # =====================================================

    print("\n\nTESTING VectorBuffer")
    print("-" * 50)

    vectors.push({
        "job_id": "job001",
        "chunk_id": 1,
        "model": "bge-small",
        "vector": [0.12, 0.45, 0.78]
    })

    vectors.push({
        "job_id": "job001",
        "chunk_id": 2,
        "model": "bge-small",
        "vector": [1.1, 2.2, 3.3]
    })

    print("\nAll Vectors")
    print(vectors.list())

    print("\nVectors by Job")
    print(vectors.get_by_job_id("job001"))

    print("\nClaim Vector")
    print(vectors.pop_pending())

    vector = vectors.list(limit=1)[0]

    vectors.update(vector["id"], model="e5-large")

    print("\nUpdated Vector")
    print(vectors.get(vector["id"]))

    vectors.delete(vector["id"])

    print("\nRemaining Vectors")
    print(vectors.list())

    print("\n")
    print("=" * 70)
    print("ALL TESTS FINISHED")
    print("=" * 70)
