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

# job_id stopped being derived from content (see discoverer/domain/hashing.py);
# it is now an opaque surrogate key, stable for the life of a file's index
# entry. These three columns carry the identity/change-detection concerns that
# used to be smuggled into job_id itself, kept deliberately separate from it:
#   - path_normalized: the lookup key discovery matches an on-disk file against
#     ("is this a file I already know about, just possibly moved"). Unique, not
#     PRIMARY KEY, so it can be added to an existing table without touching
#     job_id's own constraint.
#   - content_hash: full-file content hash, used ONLY to decide "did the bytes
#     actually change" -- never as identity, which is what job_id being
#     content-derived got wrong before.
#   - extracted_text_hash: reserved for a same-content-different-encoding gate
#     (a DOCX/PDF re-save can change content_hash with no visible text change);
#     column exists now so the schema doesn't need a second migration when that
#     gate is wired up, but nothing writes to it yet -- see docs/CHANGELOG.md.
# ALTER, not part of CREATE TABLE: CREATE TABLE IF NOT EXISTS is a no-op against
# an existing table and cannot add a column to it (see CLAUDE.md).
METADATA_IDENTITY_COLUMNS = """
    ALTER TABLE metadata ADD COLUMN IF NOT EXISTS path_normalized TEXT;
    ALTER TABLE metadata ADD COLUMN IF NOT EXISTS content_hash TEXT;
    ALTER TABLE metadata ADD COLUMN IF NOT EXISTS extracted_text_hash TEXT;
    -- UNIQUE INDEX rather than a UNIQUE column constraint so it can be added
    -- additively; Postgres allows any number of NULLs through a unique index,
    -- so pre-existing rows (path_normalized NULL until next touched by
    -- discovery) do not collide with each other or block this from running.
    CREATE UNIQUE INDEX IF NOT EXISTS idx_metadata_path_normalized
        ON metadata(path_normalized);
"""

# Per-page content hash for paginated formats (PDF today). Lets a one-page edit
# in a large document re-process only that page instead of the whole file --
# see docs/indexing/pipeline/4.extraction.md. Child of metadata, so removing a
# file's metadata row cleans these up automatically.
PAGES_TABLE = """
    CREATE TABLE IF NOT EXISTS pages (
        job_id TEXT NOT NULL REFERENCES metadata(job_id) ON DELETE CASCADE,
        page_number INTEGER NOT NULL,
        content_hash TEXT NOT NULL,
        PRIMARY KEY (job_id, page_number)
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


# Desktop is one process, one user, one machine -- there is exactly one
# "current settings", not a row per something. CHECK(id=1) makes a second row
# structurally impossible rather than merely a convention nothing enforces.
# Columns mirror GenerationConfig/ImageAnalysisConfig/EmbeddingConfig's own
# fields plus RetrievalConfig.default_top_k -- nothing stored here that isn't
# already a field on one of those dataclasses. ollama_base_url is shared
# across all three roles rather than three near-duplicate columns: LLM/VLM/
# embedding all point at the same local Ollama server in practice (their own
# for_ollama() presets already default to the same host:port).
SETTINGS_TABLE = """
    CREATE TABLE IF NOT EXISTS app_settings (
        id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),
        llm_provider TEXT NOT NULL DEFAULT 'groq',
        llm_model TEXT,
        llm_base_url TEXT,
        llm_temperature DOUBLE PRECISION,
        llm_max_tokens INTEGER,
        llm_context_tokens INTEGER,
        vlm_provider TEXT NOT NULL DEFAULT 'groq',
        vlm_model TEXT,
        vlm_base_url TEXT,
        embedding_provider TEXT NOT NULL DEFAULT 'local',
        embedding_model TEXT,
        embedding_dimension INTEGER,
        ollama_base_url TEXT NOT NULL DEFAULT 'http://localhost:11434',
        default_top_k INTEGER,
        search_mode TEXT,
        reranking_enabled BOOLEAN,
        updated_at TIMESTAMPTZ NOT NULL
    );
"""

# Chat sessions + their messages, for Ask's multi-turn conversation memory
# and multi-chat tray. No user_id column on either table: desktop has no
# multi-user concept, and cloud's per-tenant database *is* the isolation
# boundary (same as metadata/chunks above) -- one schema, unmodified, for
# both apps. `id` is client-generated (crypto.randomUUID()), not a DB
# sequence, so the frontend can start a chat with no round-trip.
CHAT_SESSIONS_TABLE = """
    CREATE TABLE IF NOT EXISTS chat_sessions (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL
    );
"""

# Child of chat_sessions; ON DELETE CASCADE so deleting a chat removes its
# messages in one statement, same pattern as pages/chunks -> metadata above.
# citations is JSON-encoded text (json.dumps/loads), not JSONB -- matches
# the only existing precedent for structured data in a TEXT column
# (buffer.py's vector buffer), rather than introducing JSONB as a new
# pattern for one table.
CHAT_MESSAGES_TABLE = """
    CREATE TABLE IF NOT EXISTS chat_messages (
        id BIGSERIAL PRIMARY KEY,
        session_id TEXT NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
        role TEXT NOT NULL,
        text TEXT NOT NULL,
        citations TEXT,
        created_at TIMESTAMPTZ NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON chat_messages(session_id, id);
    -- The chat agent's propose_organization tool attaches a pending plan
    -- (planId + summary) to the assistant message that proposed it, so
    -- reopening the chat later still renders a clickable plan card -- not
    -- just live in the SSE stream that produced it. JSON-encoded TEXT, same
    -- pattern as `citations` above, for the same reason (matches the only
    -- existing precedent for structured data in this table). ADD COLUMN, not
    -- a second CREATE TABLE IF NOT EXISTS -- that cannot add a column to an
    -- already-existing table (see CLAUDE.md).
    ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS pending_action TEXT;
"""


# Organization history: what a run actually moved, so it can still be undone
# after the process that planned it is gone. The in-memory LangGraph
# checkpointer (MemorySaver) holds the paused plan, which is correct -- an
# unapplied plan is genuinely worthless after a restart. An APPLIED one is not:
# the files really moved, and "you can no longer undo that because the backend
# restarted" is not an acceptable answer for a feature that rearranged someone's
# documents.
#
# Only executed moves are recorded. Proposals are not history.
ORGANIZATION_RUNS_TABLE = """
    CREATE TABLE IF NOT EXISTS organization_runs (
        run_id TEXT PRIMARY KEY,
        root_path TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL,
        -- applied -> undoable; undone -> already reversed. Kept as a status
        -- rather than deleting the row on undo, so the history stays a record
        -- of what happened rather than only of what is still reversible.
        status TEXT NOT NULL DEFAULT 'applied'
    );
"""

ORGANIZATION_OPERATIONS_TABLE = """
    CREATE TABLE IF NOT EXISTS organization_operations (
        operation_id BIGSERIAL PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES organization_runs(run_id) ON DELETE CASCADE,
        job_id TEXT,
        old_path TEXT NOT NULL,
        new_path TEXT NOT NULL,
        category TEXT,
        confidence TEXT,
        created_at TIMESTAMPTZ NOT NULL,
        status TEXT NOT NULL DEFAULT 'done'
    );
    CREATE INDEX IF NOT EXISTS idx_org_ops_run ON organization_operations(run_id);
"""
# job_id is deliberately NOT a foreign key to metadata(job_id): a file can be
# removed from the index after being moved, and losing the ability to undo a
# move because the file was later unindexed would be a strange coupling. The
# column is a best-effort link for the metadata.path sync, not an integrity
# constraint.

# ── Omni usage accounting / licensing ────────────────────────────────────
# A license key is bought once and never expires (like coins, not a
# subscription): redeeming one tops up a single running balance rather than
# creating a per-key record with its own limit. "singleton" is the only row
# this table will ever hold -- one balance per database, matching how a
# desktop install or a cloud tenant is already the whole isolation unit
# (chat_sessions carries no user_id for the same reason).
OMNI_BALANCE_TABLE = """
    CREATE TABLE IF NOT EXISTS omni_balance (
        id TEXT PRIMARY KEY,
        omni_limit BIGINT NOT NULL DEFAULT 0,
        omnis_consumed BIGINT NOT NULL DEFAULT 0,
        updated_at TIMESTAMPTZ NOT NULL
    );
"""

OMNI_BALANCE_SEED = """
    INSERT INTO omni_balance (id, omni_limit, omnis_consumed, updated_at)
    VALUES ('singleton', 0, 0, now())
    ON CONFLICT (id) DO NOTHING;
"""

# One row per redeemed key, keyed by the key's own license_id -- the only
# thing preventing the same key being redeemed twice for double credit
# (PostgresLicenseStore.redeem INSERTs here and the balance top-up in the
# same connection, so a conflict here means the top-up never happens either).
LICENSE_REDEMPTIONS_TABLE = """
    CREATE TABLE IF NOT EXISTS license_redemptions (
        license_id TEXT PRIMARY KEY,
        omni_amount BIGINT NOT NULL,
        redeemed_at TIMESTAMPTZ NOT NULL
    );
"""

# The permanent, auditable record of what each indexing job was charged --
# the source of truth behind omni_balance.omnis_consumed and the per-file/
# per-folder usage stats. Deliberately NOT FK'd to jobs (transient; pruned by
# housekeeping once a job reaches 'done', which would cascade-delete this
# audit trail) or to metadata (a reservation is made in EmbeddingWorker,
# before StorageWorker ever writes the permanent metadata row for a
# first-time index) -- same reasoning vectors_table() gives for not FK'ing to
# chunks.
OMNI_USAGE_TABLE = """
    CREATE TABLE IF NOT EXISTS omni_usage (
        job_id TEXT PRIMARY KEY,
        chunk_count INTEGER NOT NULL,
        image_count INTEGER NOT NULL,
        omnis_charged INTEGER NOT NULL,
        created_at TIMESTAMPTZ NOT NULL
    );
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
