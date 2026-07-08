"""Inline DDL for the permanent metadata table."""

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
