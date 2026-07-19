"""
Initiation scripts for the buffer tables.
One source of truth for table creation.
"""

JOBS_TABLE = """
    CREATE TABLE IF NOT EXISTS jobs (
        job_id TEXT PRIMARY KEY,
        file_path TEXT NOT NULL UNIQUE,
        status TEXT NOT NULL DEFAULT 'queued_extract',  -- REVIEW FIX (#18): documented initial state
        error_code TEXT,
        error_msg TEXT,
        retry_count INTEGER DEFAULT 0,
        retry_after TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    -- Composite index so claim_next (WHERE status = ? ORDER BY created_at) is an
    -- index range-scan instead of a sort; its leading 'status' column also serves
    -- the status-only lookups (status_counts, has_active_jobs, list_by_status).
    CREATE INDEX IF NOT EXISTS idx_jobs_claim ON jobs(status, created_at);
"""

METADATA_TABLE = """
    CREATE TABLE IF NOT EXISTS metadata_buffer (
        job_id TEXT PRIMARY KEY,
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
        updated_at TEXT NOT NULL,
        FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
    );
"""

CHUNKS_TABLE = """
    CREATE TABLE IF NOT EXISTS chunks_buffer (
        job_id TEXT NOT NULL,
        chunk_index INTEGER NOT NULL,
        text TEXT NOT NULL,
        start_offset INTEGER,
        end_offset INTEGER,
        page_number INTEGER,
        section_title TEXT,
        paragraph_index INTEGER,
        created_at TEXT NOT NULL,
        PRIMARY KEY (job_id, chunk_index),
        FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_chunks_job ON chunks_buffer(job_id);
"""

VECTORS_TABLE = """
    CREATE TABLE IF NOT EXISTS vector_buffer (
        job_id TEXT NOT NULL,
        chunk_index INTEGER NOT NULL,
        vector TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (job_id, chunk_index),
        FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_vectors_job ON vector_buffer(job_id);
"""

ALL_TABLES = [JOBS_TABLE, METADATA_TABLE, CHUNKS_TABLE, VECTORS_TABLE]