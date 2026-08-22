import os
from datetime import datetime, timezone

from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore
from omnifile.modules.shared.db_pool import get_pool
from omnifile.modules.shared.postgres_init import CHUNKS_TABLE, METADATA_TABLE
from omnifile.modules.shared.schemas import ChunkRecord


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _row_to_chunk(row: dict) -> ChunkRecord:
    return ChunkRecord(
        vector_id=row["vector_id"],
        job_id=row["job_id"],
        chunk_index=row["chunk_index"],
        text=row["text"],
        page_number=row.get("page_number"),
        section_title=row.get("section_title"),
        start_offset=row.get("start_offset"),
        end_offset=row.get("end_offset"),
        image_index=row.get("image_index", -1),
        source_kind=row.get("source_kind", "text"),
    )


class PostgresChunkStore(ChunkStore):
    """PostgreSQL adapter for the permanent chunk store."""

    def __init__(self, database_url: str | None = None):
        self.database_url = database_url or os.environ["METADATA_DATABASE_URL"]
        self._pool = get_pool(self.database_url)
        self._ensure_schema()

    def _connect(self):
        return self._pool.connection()

    def _ensure_schema(self) -> None:
        # chunks carries a foreign key to metadata, so the parent table must
        # exist first. Both statements are idempotent, so running them here
        # makes construction order irrelevant.
        with self._connect() as conn:
            conn.execute(METADATA_TABLE)
            conn.execute(CHUNKS_TABLE)
            conn.commit()

    def save_many(self, records: list[ChunkRecord]) -> None:
        if not records:
            return
        now = _utc_now()
        with self._connect() as conn, conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO chunks (
                    vector_id, job_id, image_index, chunk_index, source_kind, text,
                    page_number, section_title, start_offset, end_offset, created_at
                )
                VALUES (%(vector_id)s, %(job_id)s, %(image_index)s, %(chunk_index)s,
                        %(source_kind)s, %(text)s, %(page_number)s, %(section_title)s,
                        %(start_offset)s, %(end_offset)s, %(created_at)s)
                ON CONFLICT (vector_id) DO UPDATE SET
                    job_id = EXCLUDED.job_id,
                    image_index = EXCLUDED.image_index,
                    chunk_index = EXCLUDED.chunk_index,
                    source_kind = EXCLUDED.source_kind,
                    text = EXCLUDED.text,
                    page_number = EXCLUDED.page_number,
                    section_title = EXCLUDED.section_title,
                    start_offset = EXCLUDED.start_offset,
                    end_offset = EXCLUDED.end_offset
                """,
                [
                    {
                        "vector_id": r.vector_id,
                        "job_id": r.job_id,
                        "image_index": r.image_index,
                        "chunk_index": r.chunk_index,
                        "source_kind": r.source_kind,
                        "text": r.text,
                        "page_number": r.page_number,
                        "section_title": r.section_title,
                        "start_offset": r.start_offset,
                        "end_offset": r.end_offset,
                        "created_at": now,
                    }
                    for r in records
                ],
            )
            conn.commit()

    def get_by_vector_ids(self, vector_ids: list[int]) -> list[ChunkRecord]:
        if not vector_ids:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM chunks WHERE vector_id = ANY(%s)",
                ([int(v) for v in vector_ids],),
            ).fetchall()
        return [_row_to_chunk(row) for row in rows]

    def get_all(self) -> list[ChunkRecord]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM chunks ORDER BY job_id, chunk_index").fetchall()
        return [_row_to_chunk(row) for row in rows]

    def get_vector_ids_by_job(self, job_id: str) -> list[int]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT vector_id FROM chunks WHERE job_id = %s ORDER BY chunk_index ASC",
                (job_id,),
            ).fetchall()
        return [row["vector_id"] for row in rows]

    def get_vector_ids_by_jobs(self, job_ids: list[str]) -> list[int]:
        if not job_ids:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT vector_id FROM chunks WHERE job_id = ANY(%s)",
                (job_ids,),
            ).fetchall()
        return [row["vector_id"] for row in rows]

    def delete_by_job_id(self, job_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM chunks WHERE job_id = %s", (job_id,))
            conn.commit()

    def get_max_chunk_index(self, job_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT MAX(chunk_index) AS m FROM chunks WHERE job_id = %s",
                (job_id,),
            ).fetchone()
        return row["m"] if row and row["m"] is not None else -1

    def get_vector_ids_by_job_and_page(self, job_id: str, page_number: int) -> list[int]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT vector_id FROM chunks WHERE job_id = %s AND page_number = %s",
                (job_id, page_number),
            ).fetchall()
        return [row["vector_id"] for row in rows]

    def delete_by_job_id_and_page(self, job_id: str, page_number: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM chunks WHERE job_id = %s AND page_number = %s",
                (job_id, page_number),
            )
            conn.commit()
