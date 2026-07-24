import json
import os
from datetime import datetime, timezone
from typing import List, Optional

from omnifile.modules.buffer.contracts.buffer import (
    IArtifactBuffer,
    IImageJobQueue,
    IJobQueue,
)
from omnifile.modules.shared.buffers_init import ALL_TABLES
from omnifile.modules.shared.db_pool import get_pool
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


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PostgresBase:
    """Shared connection/query plumbing for the buffer tables.

    The buffer tables live in the same PostgreSQL database as the permanent
    stores (see shared/buffers_init.py + shared/postgres_init.py). Each call
    still borrows its own connection for the duration of one operation (so
    concurrent stage-worker threads never share a connection mid-transaction),
    but that connection now comes from a process-wide pool shared by every
    adapter pointed at this URL (see shared/db_pool.py) instead of opening a
    brand new TCP connection every time.
    """

    def __init__(self, database_url: str | None = None):
        self.database_url = database_url or os.environ["METADATA_DATABASE_URL"]
        self._pool = get_pool(self.database_url)
        self._init_db()

    def _conn(self):
        return self._pool.connection()

    def _init_db(self):
        with self._conn() as conn:
            for sql in ALL_TABLES:
                conn.execute(sql)
            conn.commit()

    def _execute(self, sql: str, params: tuple = ()) -> None:
        with self._conn() as conn:
            conn.execute(sql, params)
            conn.commit()

    def _executemany(self, sql: str, seq_of_params: List[tuple]) -> None:
        """Write many rows in ONE transaction (one commit)."""
        if not seq_of_params:
            return
        with self._conn() as conn, conn.cursor() as cur:
            cur.executemany(sql, seq_of_params)
            conn.commit()

    def _fetchone(self, sql: str, params: tuple = ()) -> Optional[dict]:
        with self._conn() as conn:
            row = conn.execute(sql, params).fetchone()
            return dict(row) if row else None

    def _fetchall(self, sql: str, params: tuple = ()) -> List[dict]:
        with self._conn() as conn:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]


class JobsBuffer(IJobQueue, PostgresBase):
    """The single queue for all indexing jobs."""

    def __init__(self, database_url: str | None = None):
        PostgresBase.__init__(self, database_url)

    def save(self, record: dict) -> str:
        now = _now()
        with self._conn() as conn:
            # A conflict on file_path (not job_id) means a stale job from a
            # previous content version of this same file is still on record --
            # discovery_producer.seed()'s dedup gives a changed file a NEW
            # job_id, so file_path's UNIQUE constraint would otherwise make
            # this INSERT a silent no-op (ON CONFLICT DO NOTHING covers any
            # conflict), leaving the child buffer tables to insert against a
            # job_id that was never written -- a ForeignKeyViolation. Clearing
            # the old row first (cascading its now-superseded buffer rows) lets
            # the new content version enqueue cleanly.
            conn.execute(
                "DELETE FROM jobs WHERE file_path = %s AND job_id != %s",
                (record["file_path"], record["job_id"]),
            )
            conn.execute(
                """INSERT INTO jobs (job_id, file_path, status, created_at, updated_at)
                   VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                # REVIEW FIX (#18): default to documented initial state (queued_extract)
                (record["job_id"], record["file_path"], record.get("status", JobStatus.QUEUED_EXTRACT.value), now, now),
            )
            conn.commit()
        return record["job_id"]

    def claim_next(self, from_status: str, to_status: str) -> Optional[dict]:
        with self._conn() as conn:
            # REVIEW FIX (#18): skip jobs whose retry_after is still in the future.
            # FOR UPDATE SKIP LOCKED holds the row lock until commit below, so
            # two workers can never claim the same job, and a worker already
            # holding a row's lock never blocks another worker's claim.
            row = conn.execute(
                "SELECT * FROM jobs WHERE status = %s AND (retry_after IS NULL OR retry_after <= %s) "
                "ORDER BY created_at ASC LIMIT 1 FOR UPDATE SKIP LOCKED",
                (from_status, _now()),
            ).fetchone()
            if row is None:
                conn.commit()
                return None
            now = _now()
            conn.execute("UPDATE jobs SET status = %s, updated_at = %s WHERE job_id = %s", (to_status, now, row["job_id"]))
            conn.commit()
            return {**dict(row), "status": to_status, "updated_at": now}

    def update_status(self, job_id: str, status: str, **kwargs) -> None:
        fields = {"status": status, "updated_at": _now()}
        fields.update(kwargs)
        columns = ", ".join(f"{k} = %s" for k in fields)
        self._execute(f"UPDATE jobs SET {columns} WHERE job_id = %s",(*fields.values(), job_id))

    def get_by_job_id(self, job_id: str) -> List[dict]:
        row = self._fetchone("SELECT * FROM jobs WHERE job_id = %s", (job_id,))
        return [row] if row else []

    def delete_by_job_id(self, job_id: str) -> None:
        self._execute("DELETE FROM jobs WHERE job_id = %s", (job_id,))

    def exists(self, file_path: str) -> bool:
        row = self._fetchone("SELECT 1 FROM jobs WHERE file_path = %s LIMIT 1", (file_path,))
        return row is not None

    def list_by_status(self, status: str) -> List[dict]:
        """Return all job records currently in ``status`` (oldest first).

        Used by the HousekeepingWorker to sweep 'done' / stuck '*-ing' / 'failed'
        jobs. The stage workers never scan by status -- they use claim_next --
        so this read-only helper lives outside the IJobQueue claim contract.
        """
        return self._fetchall(
            "SELECT * FROM jobs WHERE status = %s ORDER BY updated_at ASC", (status,)
        )

    def list_by_path_prefix(self, prefix: str) -> List[dict]:
        # starts_with(), not LIKE + '%' -- prefix is a filesystem path (see
        # PostgresMetadataDB.list_job_ids_by_path_prefix for the same reasoning).
        return self._fetchall(
            "SELECT * FROM jobs WHERE starts_with(file_path, %s)", (prefix,)
        )

    def has_active_jobs(self) -> bool:
        """True while any job is still mid-pipeline (a queued_* or *-ing state).

        The TextIndexingEngine polls this to decide when a run has drained: once
        discovery has finished AND no job is active, every file has reached a
        terminal state (done/failed). DONE and FAILED are intentionally excluded
        so a run does not block forever on files that legitimately failed.
        """
        row = self._fetchone(
            "SELECT 1 FROM jobs WHERE status = ANY(%s) LIMIT 1",
            (list(_ACTIVE_STATUSES),),
        )
        return row is not None

    def status_counts(self) -> dict:
        """Return a {status: count} snapshot across all jobs (for status()/monitoring)."""
        rows = self._fetchall(
            "SELECT status, COUNT(*) AS n FROM jobs GROUP BY status"
        )
        return {row["status"]: row["n"] for row in rows}


class ExtractedImagesQueue(IImageJobQueue, PostgresBase):
    """Queue for images extracted from documents. Many rows can share one
    parent job_id; PK is the image's own id.

    Scaffolding: nothing currently writes to this table -- the extraction
    stage does not yet emit embedded-image rows. See
    modules/image_analysis/application/image_worker.py.
    """

    def __init__(self, database_url: str | None = None):
        PostgresBase.__init__(self, database_url)

    def save(self, record: dict) -> str:
        now = _now()
        self._execute(
            """INSERT INTO extracted_images
               (image_id, job_id, image_path, page_number, image_index,
                bbox_x0, bbox_y0, bbox_x1, bbox_y1, status, created_at, updated_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT DO NOTHING""",
            (record["image_id"], record["job_id"], record["image_path"],
             record.get("page_number"), record.get("image_index"),
             *(record.get("bounding_box") or (None, None, None, None)),
             record.get("status", JobStatus.QUEUED_ANALYZE_IMAGE.value), now, now),
        )
        return record["image_id"]

    def claim_next(self, from_status: str, to_status: str) -> Optional[dict]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM extracted_images WHERE status = %s AND (retry_after IS NULL OR retry_after <= %s) "
                "ORDER BY created_at ASC LIMIT 1 FOR UPDATE SKIP LOCKED",
                (from_status, _now()),
            ).fetchone()
            if row is None:
                conn.commit()
                return None
            now = _now()
            conn.execute(
                "UPDATE extracted_images SET status = %s, updated_at = %s WHERE image_id = %s",
                (to_status, now, row["image_id"]),
            )
            conn.commit()
            return {**dict(row), "status": to_status, "updated_at": now}

    def update_status(self, image_id: str, status: str, **kwargs) -> None:
        fields = {"status": status, "updated_at": _now()}
        fields.update(kwargs)
        columns = ", ".join(f"{k} = %s" for k in fields)
        self._execute(
            f"UPDATE extracted_images SET {columns} WHERE image_id = %s",
            (*fields.values(), image_id),
        )

    def get_by_job_id(self, job_id: str) -> List[dict]:
        return self._fetchall(
            "SELECT * FROM extracted_images WHERE job_id = %s ORDER BY image_index ASC",
            (job_id,),
        )

    def delete_by_job_id(self, job_id: str) -> None:
        self._execute("DELETE FROM extracted_images WHERE job_id = %s", (job_id,))


class MetadataBuffer(IArtifactBuffer, PostgresBase):
    """Buffer for basic and inferred file metadata."""

    def __init__(self, database_url: str | None = None):
        PostgresBase.__init__(self, database_url)

    def save(self, record: dict) -> str:
        now = _now()
        self._execute(
            """INSERT INTO metadata_buffer
               (job_id, path, name, extension, size_bytes, created_at_file, last_modified,
                title, author, page_count, language, summary, created_at, updated_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (job_id) DO UPDATE SET
                   path = EXCLUDED.path, name = EXCLUDED.name, extension = EXCLUDED.extension,
                   size_bytes = EXCLUDED.size_bytes, created_at_file = EXCLUDED.created_at_file,
                   last_modified = EXCLUDED.last_modified, title = EXCLUDED.title,
                   author = EXCLUDED.author, page_count = EXCLUDED.page_count,
                   language = EXCLUDED.language, summary = EXCLUDED.summary,
                   updated_at = EXCLUDED.updated_at""",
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
        columns = ", ".join(f"{k} = %s" for k in fields)
        self._execute(
            f"UPDATE metadata_buffer SET {columns} WHERE job_id = %s",
            (*fields.values(), job_id)
        )

    def get_by_job_id(self, job_id: str) -> List[dict]:
        row = self._fetchone("SELECT * FROM metadata_buffer WHERE job_id = %s", (job_id,))
        return [row] if row else []

    def delete_by_job_id(self, job_id: str) -> None:
        self._execute("DELETE FROM metadata_buffer WHERE job_id = %s", (job_id,))

class ChunksBuffer(IArtifactBuffer, PostgresBase):
    """Buffer for extracted text chunks. PK is (job_id, chunk_index)."""

    def __init__(self, database_url: str | None = None):
        PostgresBase.__init__(self, database_url)

    _INSERT_SQL = """INSERT INTO chunks_buffer
               (job_id, chunk_index, text, start_offset, end_offset,
                page_number, section_title, paragraph_index, created_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (job_id, chunk_index) DO UPDATE SET
                   text = EXCLUDED.text, start_offset = EXCLUDED.start_offset,
                   end_offset = EXCLUDED.end_offset, page_number = EXCLUDED.page_number,
                   section_title = EXCLUDED.section_title, paragraph_index = EXCLUDED.paragraph_index,
                   created_at = EXCLUDED.created_at"""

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
            "SELECT * FROM chunks_buffer WHERE job_id = %s ORDER BY chunk_index ASC",
            (job_id,)
        )

    def delete_by_job_id(self, job_id: str) -> None:
        self._execute("DELETE FROM chunks_buffer WHERE job_id = %s", (job_id,))

class ImageAnalysisBuffer(IArtifactBuffer, PostgresBase):
    """Buffer for image analysis results. PK is (job_id, image_index).

    Scaffolding: nothing currently writes to this table -- see
    modules/image_analysis/application/image_worker.py.
    """

    def __init__(self, database_url: str | None = None):
        PostgresBase.__init__(self, database_url)

    _INSERT_SQL = """INSERT INTO image_analysis_buffer
               (job_id, image_index, image_path, parent_document, page_number,
                bbox_x0, bbox_y0, bbox_x1, bbox_y1, image_type, caption,
                ocr_text, detected_objects, scene, created_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (job_id, image_index) DO UPDATE SET
                   image_path = EXCLUDED.image_path, parent_document = EXCLUDED.parent_document,
                   page_number = EXCLUDED.page_number, bbox_x0 = EXCLUDED.bbox_x0,
                   bbox_y0 = EXCLUDED.bbox_y0, bbox_x1 = EXCLUDED.bbox_x1, bbox_y1 = EXCLUDED.bbox_y1,
                   image_type = EXCLUDED.image_type, caption = EXCLUDED.caption,
                   ocr_text = EXCLUDED.ocr_text, detected_objects = EXCLUDED.detected_objects,
                   scene = EXCLUDED.scene, created_at = EXCLUDED.created_at"""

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
            "SELECT * FROM image_analysis_buffer WHERE job_id = %s ORDER BY image_index ASC",
            (job_id,),
        )
        for row in rows:
            row["detected_objects"] = json.loads(row["detected_objects"])
        return rows

    def delete_by_job_id(self, job_id: str) -> None:
        self._execute("DELETE FROM image_analysis_buffer WHERE job_id = %s", (job_id,))

class VectorBuffer(IArtifactBuffer, PostgresBase):
    """Buffer for embedding vectors. PK is (job_id, chunk_index)."""

    def __init__(self, database_url: str | None = None):
        PostgresBase.__init__(self, database_url)

    _INSERT_SQL = (
        "INSERT INTO vector_buffer (job_id, chunk_index, vector, created_at) "
        "VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (job_id, chunk_index) DO UPDATE SET vector = EXCLUDED.vector, created_at = EXCLUDED.created_at"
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
            "SELECT * FROM vector_buffer WHERE job_id = %s ORDER BY chunk_index ASC",
            (job_id,)
        )
        for row in rows:
            row["vector"] = json.loads(row["vector"])
        return rows

    def delete_by_job_id(self, job_id: str) -> None:
        self._execute("DELETE FROM vector_buffer WHERE job_id = %s", (job_id,))
