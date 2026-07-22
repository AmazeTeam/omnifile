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

# Scaffolding for the (not-yet-wired) image analysis stage -- see
# modules/image_analysis/application/image_worker.py. Additive: nothing in the
# text pipeline reads these tables yet.
EXTRACTED_IMAGES_TABLE = """
    CREATE TABLE IF NOT EXISTS extracted_images (
        image_id TEXT PRIMARY KEY,
        job_id TEXT NOT NULL,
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
        updated_at TEXT NOT NULL,
        FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_extracted_images_claim ON extracted_images(status, created_at);
    CREATE INDEX IF NOT EXISTS idx_extracted_images_job ON extracted_images(job_id);
"""

IMAGE_ANALYSIS_TABLE = """
    CREATE TABLE IF NOT EXISTS image_analysis_buffer (
        job_id TEXT NOT NULL,
        image_index INTEGER NOT NULL,
        image_path TEXT NOT NULL,
        parent_document TEXT,
        page_number INTEGER,
        bbox_x0 INTEGER,
        bbox_y0 INTEGER,
        bbox_x1 INTEGER,
        bbox_y1 INTEGER,
        image_type TEXT,
        caption TEXT,
        ocr_text TEXT,
        detected_objects TEXT,
        scene TEXT,
        created_at TEXT NOT NULL,
        PRIMARY KEY (job_id, image_index),
        FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_image_analysis_job ON image_analysis_buffer(job_id);
"""

ALL_TABLES = [
    JOBS_TABLE, METADATA_TABLE, CHUNKS_TABLE, VECTORS_TABLE,
    EXTRACTED_IMAGES_TABLE, IMAGE_ANALYSIS_TABLE,
]
