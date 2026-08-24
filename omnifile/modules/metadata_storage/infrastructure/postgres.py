import os
from datetime import datetime, timezone
from pathlib import Path

from omnifile.modules.discoverer.domain.hashing import normalize_path
from omnifile.modules.shared.schemas import (
    BasicMetadata,
    FilterClause,
    InferredMetadata,
    MetadataRecord,
)
from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
from omnifile.modules.metadata_storage.domain.mappers import (
    basic_to_columns,
    inferred_to_columns,
    row_to_record,
)
from omnifile.modules.shared.db_pool import get_pool
from omnifile.modules.shared.postgres_init import (
    METADATA_IDENTITY_COLUMNS,
    METADATA_TABLE,
    PAGES_TABLE,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


# FilterClause.field -> real metadata column. Deliberately a fixed dict, not
# a pass-through of the clause's own field string -- see
# list_job_ids_matching's docstring/comment for why. Keep in sync with
# retrieval/domain/filter_registry.py's FILTER_REGISTRY entries (every
# pre-fusion field there needs an entry here).
_FILTER_COLUMN_BY_FIELD = {
    "extension": "extension",
    "size_bytes": "size_bytes",
    "last_modified": "last_modified",
    "indexed_at": "created_at",
    "folder": "path_normalized",
}


class PostgresMetadataDB(MetadataDB):
    """PostgreSQL adapter for permanent on-disk metadata storage."""

    def __init__(self, database_url: str | None = None):
        self.database_url = database_url or os.environ["METADATA_DATABASE_URL"]
        self._pool = get_pool(self.database_url)
        self._ensure_schema()

    def _connect(self):
        return self._pool.connection()

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(METADATA_TABLE)
            # Separate statements, run after the table exists: CREATE TABLE IF
            # NOT EXISTS cannot add a column to an already-existing table, and
            # pages() has its own FK onto metadata(job_id).
            conn.execute(METADATA_IDENTITY_COLUMNS)
            conn.execute(PAGES_TABLE)
            # Backfill for rows written before job_id became opaque: without
            # this, MetadataDB.get_by_path can never find them (path_normalized
            # is NULL, and SQL's NULL = 'x' is never true), so the very first
            # post-upgrade scan of a pre-existing file would find no match,
            # mint it a brand new job_id, and fully re-index it -- leaving the
            # old row orphaned forever. Exactly the duplication bug this whole
            # feature exists to fix, just moved to trigger once at upgrade
            # time. Mirrors hashing.normalize_path(): lower-case, trailing
            # dots/spaces stripped. content_hash is deliberately NOT
            # backfilled here (would need to re-read every file from disk);
            # its absence only costs one avoidable re-index per touched file
            # if that file's stat happens to differ before its content_hash is
            # first populated -- real work, but never a duplicate row.
            conn.execute(
                "UPDATE metadata SET path_normalized = lower(rtrim(path, '. ')) "
                "WHERE path_normalized IS NULL AND path IS NOT NULL"
            )
            conn.commit()

    def upsert_basic(self, job_id: str, metadata: BasicMetadata) -> None:
        columns = basic_to_columns(metadata)
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO metadata (
                    job_id, path, name, extension, size_bytes,
                    created_at_file, last_modified, created_at, updated_at
                )
                VALUES (%(job_id)s, %(path)s, %(name)s, %(extension)s, %(size_bytes)s,
                        %(created_at_file)s, %(last_modified)s, %(created_at)s, %(updated_at)s)
                ON CONFLICT (job_id) DO UPDATE SET
                    path = EXCLUDED.path,
                    name = EXCLUDED.name,
                    extension = EXCLUDED.extension,
                    size_bytes = EXCLUDED.size_bytes,
                    created_at_file = EXCLUDED.created_at_file,
                    last_modified = EXCLUDED.last_modified,
                    updated_at = EXCLUDED.updated_at
                """,
                {"job_id": job_id, **columns, "created_at": now, "updated_at": now},
            )
            conn.commit()

    def upsert_inferred(self, job_id: str, metadata: InferredMetadata) -> None:
        columns = inferred_to_columns(metadata)
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO metadata (
                    job_id, title, author, page_count, language, summary,
                    created_at, updated_at
                )
                VALUES (%(job_id)s, %(title)s, %(author)s, %(page_count)s, %(language)s,
                        %(summary)s, %(created_at)s, %(updated_at)s)
                ON CONFLICT (job_id) DO UPDATE SET
                    title = EXCLUDED.title,
                    author = EXCLUDED.author,
                    page_count = EXCLUDED.page_count,
                    language = EXCLUDED.language,
                    summary = EXCLUDED.summary,
                    updated_at = EXCLUDED.updated_at
                """,
                {"job_id": job_id, **columns, "created_at": now, "updated_at": now},
            )
            conn.commit()

    def exists(self, job_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM metadata WHERE job_id = %s LIMIT 1",
                (job_id,),
            ).fetchone()
        return row is not None

    def get_by_job_id(self, job_id: str) -> MetadataRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM metadata WHERE job_id = %s",
                (job_id,),
            ).fetchone()
        if row is None:
            return None
        return row_to_record(job_id, row)

    def get_many_by_job_ids(self, job_ids: list[str]) -> list[MetadataRecord]:
        """Every requested record in ONE query (see the port's docstring).

        ``= ANY(%s)`` rather than a generated ``IN (...)`` list: the parameter
        stays a single bound array however many ids there are, so there is no
        statement-per-batch-size to re-plan and no interpolation to get wrong.
        """
        if not job_ids:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM metadata WHERE job_id = ANY(%s)",
                (list(job_ids),),
            ).fetchall()
        return [row_to_record(row["job_id"], row) for row in rows]

    def delete_by_job_id(self, job_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM metadata WHERE job_id = %s",
                (job_id,),
            )
            conn.commit()
            return cursor.rowcount > 0

    def count_files(self) -> int:
        # Aliased: this connection uses a dict row factory, so positional
        # indexing raises KeyError rather than returning the count.
        with self._connect() as conn:
            row = conn.execute("SELECT count(*) AS n FROM metadata").fetchone()
        return int(row["n"]) if row else 0

    def update_path(self, job_id: str, new_path: str) -> None:
        """Persist a file's new path after it was renamed or moved.

        Also refreshes ``name``, ``extension``, and ``path_normalized`` --
        all three are derived from the path and were previously left stale
        after a rename (only ``path`` itself was updated). A stale ``name``
        showed the pre-rename filename forever; a stale ``path_normalized``
        is worse, since get_by_path/discovery's fast "unchanged"/"touched"
        checks key off it -- leaving it unrefreshed meant every scan AFTER
        a rename would keep missing the cheap-path match at the file's new
        location and fall through to the expensive rename-reconciliation
        path again, indefinitely, even though the file had stopped moving.
        Mirrors discoverer/infrastructure/discoverer.py's own
        name=path.stem / extension=path.suffix.lower().lstrip('.') and
        hashing.normalize_path, so a renamed file's row matches what a
        freshly-discovered file at the same path would get.
        """
        path_obj = Path(new_path)
        with self._connect() as conn:
            conn.execute(
                "UPDATE metadata SET path = %s, path_normalized = %s, "
                "name = %s, extension = %s, updated_at = %s WHERE job_id = %s",
                (
                    str(new_path),
                    normalize_path(new_path),
                    path_obj.stem,
                    path_obj.suffix.lower().lstrip("."),
                    _utc_now(),
                    job_id,
                ),
            )
            conn.commit()

    def upsert_page_hashes(self, job_id: str, hashes: dict) -> None:
        if not hashes:
            return
        with self._connect() as conn, conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO pages (job_id, page_number, content_hash)
                VALUES (%(job_id)s, %(page_number)s, %(content_hash)s)
                ON CONFLICT (job_id, page_number) DO UPDATE SET
                    content_hash = EXCLUDED.content_hash
                """,
                [
                    {"job_id": job_id, "page_number": page_number, "content_hash": h}
                    for page_number, h in hashes.items()
                ],
            )
            conn.commit()

    def get_page_hashes(self, job_id: str) -> dict:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT page_number, content_hash FROM pages WHERE job_id = %s",
                (job_id,),
            ).fetchall()
        return {row["page_number"]: row["content_hash"] for row in rows}

    def delete_page_hashes(self, job_id: str, page_numbers) -> None:
        page_numbers = list(page_numbers)
        if not page_numbers:
            return
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM pages WHERE job_id = %s AND page_number = ANY(%s)",
                (job_id, page_numbers),
            )
            conn.commit()

    def get_by_path(self, path_normalized: str) -> MetadataRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM metadata WHERE path_normalized = %s",
                (path_normalized,),
            ).fetchone()
        if row is None:
            return None
        return row_to_record(row["job_id"], row)

    def update_stat(self, job_id: str, size_bytes: int, last_modified) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE metadata SET size_bytes = %s, last_modified = %s, "
                "updated_at = %s WHERE job_id = %s",
                (size_bytes, last_modified, _utc_now(), job_id),
            )
            conn.commit()

    def upsert_identity(
        self, job_id: str, path: str, path_normalized: str, content_hash: str
    ) -> None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO metadata (
                    job_id, path, path_normalized, content_hash, created_at, updated_at
                )
                VALUES (%(job_id)s, %(path)s, %(path_normalized)s, %(content_hash)s,
                        %(created_at)s, %(updated_at)s)
                ON CONFLICT (job_id) DO UPDATE SET
                    path_normalized = EXCLUDED.path_normalized,
                    content_hash = EXCLUDED.content_hash,
                    updated_at = EXCLUDED.updated_at
                """,
                {
                    "job_id": job_id,
                    "path": path,
                    "path_normalized": path_normalized,
                    "content_hash": content_hash,
                    "created_at": now,
                    "updated_at": now,
                },
            )
            conn.commit()

    def list_job_ids_by_path_prefix(self, prefix: str) -> list[str]:
        # starts_with(), not LIKE + '%' -- prefix is a filesystem path, which
        # can legitimately contain '%' or '_' (LIKE wildcards); starts_with()
        # compares literally, no escaping needed.
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT job_id FROM metadata WHERE starts_with(path, %s)",
                (prefix,),
            ).fetchall()
        return [row["job_id"] for row in rows]

    def list_job_ids_matching(self, filters: list[FilterClause]) -> list[str]:
        if not filters:
            return []
        clauses: list[str] = []
        params: list = []
        for f in filters:
            # f.field is already constrained to FILTER_REGISTRY's keys by
            # FilterClause.__post_init__ -- this dict is a second, independent
            # whitelist mapping it to a real column, so f.field itself never
            # becomes part of the SQL string (same "closed vocabulary, never a
            # raw external string into SQL" precedent as path_safety.py's
            # validate_move).
            column = _FILTER_COLUMN_BY_FIELD[f.field]
            if f.operator == "in":
                clauses.append(f"{column} = ANY(%s)")
                params.append(f.value)
            elif f.operator == "eq":
                clauses.append(f"{column} = %s")
                params.append(f.value)
            elif f.operator == "gte":
                clauses.append(f"{column} >= %s")
                params.append(f.value)
            elif f.operator == "lte":
                clauses.append(f"{column} <= %s")
                params.append(f.value)
            elif f.operator == "between":
                clauses.append(f"{column} BETWEEN %s AND %s")
                params.extend(f.value)
            elif f.operator == "prefix":
                # starts_with(), not LIKE + '%' -- same reasoning as
                # list_job_ids_by_path_prefix: a real path may legitimately
                # contain '%'/'_', which LIKE would treat as wildcards.
                # normalize_folder_prefix() is expected to have already been
                # applied to f.value by the caller (mirrors count_by_path_prefixes'
                # contract above).
                clauses.append(f"starts_with({column}, %s)")
                params.append(f.value)

        sql = "SELECT job_id FROM metadata WHERE " + " AND ".join(clauses)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [row["job_id"] for row in rows]

    def count_by_path_prefixes(self, prefixes: list[str]) -> dict[str, int]:
        # One round trip for every folder, not one per folder: unnest the
        # prefixes into a table and left-join the counts onto it. A per-folder
        # query loop is the N+1 that took the backend down through the polled
        # status endpoint (CLAUDE.md), and Library asks for these counts on the
        # same screen that polls.
        #
        # Matched against path_normalized (discovery's own lookup key), not the
        # display path: Windows and macOS are case-insensitive, so a folder the
        # user added as "C:\\docs" must still count files stored as
        # "C:\\Docs\\a.pdf". COALESCE covers rows indexed before that column
        # existed, which postgres_init leaves NULL until the file is next
        # touched. Callers pass an already-lowercased prefix to match.
        #
        # starts_with() for the same reason as above -- a real path may contain
        # '%' or '_', which LIKE would treat as wildcards.
        if not prefixes:
            return {}
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT p.prefix AS prefix,
                       count(m.job_id) AS n
                  -- DISTINCT is load-bearing: two callers' paths can normalize
                  -- to the same prefix (on Windows, "C:\\Docs" and "c:\\docs"
                  -- are one folder). Without it unnest yields duplicate rows,
                  -- the join matches each file once per duplicate, and GROUP BY
                  -- collapses them into a single doubled count. Caught live --
                  -- a 6-document folder reported 12.
                  FROM (SELECT DISTINCT prefix
                          FROM unnest(%s::text[]) AS t(prefix)) AS p
                  LEFT JOIN metadata m
                         ON starts_with(
                                COALESCE(m.path_normalized, lower(m.path)),
                                p.prefix
                            )
                 GROUP BY p.prefix
                """,
                (list(prefixes),),
            ).fetchall()
        counts = {row["prefix"]: int(row["n"]) for row in rows}
        # A prefix that matched nothing must still appear, as 0 -- the caller
        # renders "0 documents", and a missing key would render nothing at all.
        return {prefix: counts.get(prefix, 0) for prefix in prefixes}
