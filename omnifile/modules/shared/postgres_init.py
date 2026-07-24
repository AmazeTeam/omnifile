"""
Initiation scripts for the permanent PostgreSQL tables.
One source of truth for table creation (mirrors buffers_init.py, which does the
same job for the transient buffer tables -- both now live in the same database).
"""

# pgvector must be enabled once per database before any `vector` column can be
# created. Idempotent, so every store's _ensure_schema() can execute it safely.
VECTOR_EXTENSION = "CREATE EXTENSION IF NOT EXISTS vector;"

METADATA_TABLE = """
    CREATE TABLE IF NOT EXISTS metadata (
        job_id TEXT PRIMARY KEY,
        path TEXT,
        name TEXT,
        extension TEXT,
        size_bytes BIGINT,
        created_at_file TIMESTAMPTZ,
        last_modified TIMESTAMPTZ,
        title TEXT,
        author TEXT,
        page_count INTEGER,
        language TEXT,
        summary TEXT,
        created_at TIMESTAMPTZ NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL
    );
"""

# Permanent, citable chunk store. Keyed by the vector id so a search hit
# resolves straight back to its text and location -- the vector id is a one-way
# hash of (job_id, chunk_index), so this table is the ONLY way back. It is also
# the authoritative record of which vector ids a job owns, which is what makes
# cleaning up superseded versions exact rather than guesswork.
CHUNKS_TABLE = """
    CREATE TABLE IF NOT EXISTS chunks (
        vector_id BIGINT PRIMARY KEY,
        job_id TEXT NOT NULL REFERENCES metadata(job_id) ON DELETE CASCADE,
        image_index INTEGER NOT NULL DEFAULT -1,
        chunk_index INTEGER NOT NULL,
        source_kind TEXT NOT NULL DEFAULT 'text',
        text TEXT NOT NULL,
        page_number INTEGER,
        section_title TEXT,
        start_offset INTEGER,
        end_offset INTEGER,
        created_at TIMESTAMPTZ NOT NULL,
        UNIQUE (job_id, image_index, chunk_index)
    );
    CREATE INDEX IF NOT EXISTS idx_chunks_job ON chunks(job_id);
"""


def vectors_table(dimension: int) -> str:
    """DDL for the permanent embedding store.

    Deliberately NOT FK'd to chunks(vector_id): IVectorStore is a standalone
    port with no dependency on ChunkStore, and StorageWorker only links the
    two through the shared, deterministically-derived vector_id -- not a DB
    constraint. Enforcing a FK here would break that decoupling (and this
    table's own unit tests, which exercise it without a chunks row). The
    column width is fixed at creation time (pgvector requires a static
    dimension for indexing), matching the embedding model's output size.
    """
    return f"""
        CREATE TABLE IF NOT EXISTS vectors (
            vector_id BIGINT PRIMARY KEY,
            embedding vector({dimension}) NOT NULL
        );
    """
