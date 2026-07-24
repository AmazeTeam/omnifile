"""
Initiation scripts for the buffer tables.
One source of truth for table creation. These live in the same PostgreSQL
database as the permanent stores (see postgres_init.py).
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
    -- Composite index so claim_next (WHERE status = %s ORDER BY created_at) is an
    -- index range-scan instead of a sort; its leading 'status' column also serves
    -- the status-only lookups (status_counts, has_active_jobs, list_by_status).
    CREATE INDEX IF NOT EXISTS idx_jobs_claim ON jobs(status, created_at);
"""

METADATA_TABLE = """
    CREATE TABLE IF NOT EXISTS metadata_buffer (
        job_id TEXT PRIMARY KEY REFERENCES jobs(job_id) ON DELETE CASCADE,
        path TEXT,
        name TEXT,
        extension TEXT,
        size_bytes BIGINT,
        created_at_file TEXT,
        last_modified TEXT,
        title TEXT,
        author TEXT,
        page_count INTEGER,
        language TEXT,
        summary TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
"""

# A chunk is identified within a job by (image_index, chunk_index):
# image_index = -1 is the document's own text; image_index >= 0 is text derived
# from the m-th image. The composite key keeps image-derived chunks from
# colliding with the document's text chunks under the same job_id.
CHUNKS_TABLE = """
    CREATE TABLE IF NOT EXISTS chunks_buffer (
        job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
        image_index INTEGER NOT NULL DEFAULT -1,
        chunk_index INTEGER NOT NULL,
        source_kind TEXT NOT NULL DEFAULT 'text',
        text TEXT NOT NULL,
        start_offset INTEGER,
        end_offset INTEGER,
        page_number INTEGER,
        section_title TEXT,
        paragraph_index INTEGER,
        created_at TEXT NOT NULL,
        PRIMARY KEY (job_id, image_index, chunk_index)
    );
    CREATE INDEX IF NOT EXISTS idx_chunks_buffer_job ON chunks_buffer(job_id);
"""

VECTORS_TABLE = """
    CREATE TABLE IF NOT EXISTS vector_buffer (
        job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
        image_index INTEGER NOT NULL DEFAULT -1,
        chunk_index INTEGER NOT NULL,
        vector TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (job_id, image_index, chunk_index)
    );
    CREATE INDEX IF NOT EXISTS idx_vector_buffer_job ON vector_buffer(job_id);
"""

# Queue of images pulled out of documents by the extraction stage. Each row is
# one embedded image awaiting VLM analysis; many rows share one parent job_id.
# A parent document parked in 'analyzing_images' is released to 'queued_embed'
# once none of its extracted_images rows are still non-terminal (see
# image_analysis.application.image_worker + housekeeping).
EXTRACTED_IMAGES_TABLE = """
    CREATE TABLE IF NOT EXISTS extracted_images (
        image_id TEXT PRIMARY KEY,
        job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
        image_path TEXT NOT NULL,
        page_number INTEGER,
        image_index INTEGER,
        bbox_x0 INTEGER,
        bbox_y0 INTEGER,
        bbox_x1 INTEGER,
        bbox_y1 INTEGER,
        status TEXT NOT NULL DEFAULT 'queued_analyze_image',
        error_code TEXT,
        error_msg TEXT,
        retry_count INTEGER DEFAULT 0,
        retry_after TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_extracted_images_claim ON extracted_images(status, created_at);
    CREATE INDEX IF NOT EXISTS idx_extracted_images_job ON extracted_images(job_id);
"""

# NOTE: the former image_analysis_buffer table is gone. A VLM's output is just
# text (caption + transcription), so it is written straight into chunks_buffer
# as image-derived chunks (image_index >= 0) and flows through the normal
# embed/store path -- no separate analysis-artifact table is needed.

ALL_TABLES = [
    JOBS_TABLE, METADATA_TABLE, CHUNKS_TABLE, VECTORS_TABLE,
    EXTRACTED_IMAGES_TABLE,
]
