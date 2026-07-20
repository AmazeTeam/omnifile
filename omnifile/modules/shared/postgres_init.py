"""
Initiation scripts for the permanent PostgreSQL tables.
One source of truth for table creation (mirrors buffers_init.py, which does the
same job for the transient SQLite buffers).
"""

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

# Permanent, citable chunk store. Keyed by the FAISS vector id so a search hit
# resolves straight back to its text and location -- the vector id is a one-way
# hash of (job_id, chunk_index), so this table is the ONLY way back. It is also
# the authoritative record of which vector ids a job owns, which is what makes
# cleaning up superseded versions exact rather than guesswork.
CHUNKS_TABLE = """
    CREATE TABLE IF NOT EXISTS chunks (
        vector_id BIGINT PRIMARY KEY,
        job_id TEXT NOT NULL REFERENCES metadata(job_id) ON DELETE CASCADE,
        chunk_index INTEGER NOT NULL,
        text TEXT NOT NULL,
        page_number INTEGER,
        section_title TEXT,
        start_offset INTEGER,
        end_offset INTEGER,
        created_at TIMESTAMPTZ NOT NULL,
        UNIQUE (job_id, chunk_index)
    );
    CREATE INDEX IF NOT EXISTS idx_chunks_job ON chunks(job_id);
"""
