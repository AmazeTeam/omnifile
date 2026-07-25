"""Shared, cached builders for the PRODUCT world (the folder you index + query).

The benchmark world is entirely separate and lives in omnifile.modules.benchmark
+ e2e/views/benchmark.py -- it never uses anything here.
"""
from __future__ import annotations

import os
import time

import streamlit as st

from omnifile.config.generation import GenerationConfig
from omnifile.config.retrieval import RetrievalConfig
from omnifile.config.worker import WorkerConfig

# Settings defaults (LLM + shared retrieval), initialised once per session.
_SETTINGS_DEFAULTS = {
    "llm_provider": "groq",
    "groq_model": "llama-3.3-70b-versatile",
    "ollama_base_url": "http://localhost:11434/v1",
    "ollama_model": "llama3.1",
    "temperature": 0.2,
    "max_tokens": 1024,
    "max_context_tokens": 6000,
    "default_top_k": 5,
    "default_strategy": "hybrid",
}

GROQ_MODELS = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "openai/gpt-oss-120b",
]


def init_settings() -> None:
    for key, value in _SETTINGS_DEFAULTS.items():
        st.session_state.setdefault(key, value)


@st.cache_resource(show_spinner="Loading embedding model and stores…")
def get_product_components() -> dict:
    """Build the shared adapters once. Indexing and search share ONE PgVectorStore
    so vectors written by the pipeline are visible to search without a reload."""
    from omnifile.modules.buffer.infrastructure.buffer import JobsBuffer
    from omnifile.modules.embedding.infrastructure.local_embedding import (
        LocalEmbeddingService,
    )
    from omnifile.modules.metadata_storage.infrastructure.postgres import (
        PostgresMetadataDB,
    )
    from omnifile.modules.metadata_storage.infrastructure.postgres_chunks import (
        PostgresChunkStore,
    )
    from omnifile.modules.storage.infrastructure.vectore_store_repo import PgVectorStore

    config = WorkerConfig()
    embedder = LocalEmbeddingService(config.embedding_model_name)
    metadata_db = PostgresMetadataDB(config.metadata_database_url)
    chunk_store = PostgresChunkStore(config.metadata_database_url)
    dimension = len(embedder.embed([{"chunk_id": 0, "text": "probe"}], "probe")[0].vector)
    vector_store = PgVectorStore(
        dimension=dimension,
        database_url=config.metadata_database_url,
        embedding_model=config.embedding_model_name,
    )
    # Held here (not just constructed fresh inside run_folder_index) so the UI
    # can show pending/in-flight job counts even when nothing is actively
    # indexing right now -- see search.py's "where did I leave off" panel.
    jobs = JobsBuffer(config.metadata_database_url)
    return {
        "config": config,
        "embedder": embedder,
        "metadata_db": metadata_db,
        "chunk_store": chunk_store,
        "vector_store": vector_store,
        "dimension": dimension,
        "jobs": jobs,
    }


def get_search_service(components: dict):
    """Per-session so refresh() (after indexing) rebuilds the BM25 corpus."""
    if st.session_state.get("search_service") is None:
        from omnifile.modules.retrieval.application.factory import build_search_service

        st.session_state.search_service = build_search_service(
            components["config"],
            RetrievalConfig(),
            embedder=components["embedder"],
            chunk_store=components["chunk_store"],
            vector_store=components["vector_store"],
        )
    return st.session_state.search_service


def reset_search_service() -> None:
    """Call after an index so the sparse (BM25) corpus is rebuilt on next use."""
    st.session_state.search_service = None


def generation_config() -> GenerationConfig:
    """Build a GenerationConfig from the current Settings."""
    if st.session_state.get("llm_provider") == "ollama":
        cfg = GenerationConfig.for_ollama(
            model=st.session_state["ollama_model"],
            base_url=st.session_state["ollama_base_url"],
        )
    else:
        cfg = GenerationConfig(
            model=st.session_state["groq_model"],
            api_key=os.environ.get("GROQ_API_KEY"),
        )
    cfg.temperature = float(st.session_state["temperature"])
    cfg.max_tokens = int(st.session_state["max_tokens"])
    cfg.max_context_tokens = int(st.session_state["max_context_tokens"])
    return cfg


def get_answer_service(components: dict):
    """AnswerService over the PRODUCT store, using the current LLM settings.

    Rebuilt whenever the settings signature changes (provider/model/params).
    """
    from omnifile.modules.generation.application.factory import build_answer_service
    from omnifile.modules.generation.infrastructure.openai_compatible import (
        OpenAICompatibleClient,
    )

    cfg = generation_config()
    signature = (cfg.base_url, cfg.model, cfg.temperature, cfg.max_tokens, cfg.max_context_tokens)
    if (st.session_state.get("answer_service") is None
            or st.session_state.get("answer_sig") != signature):
        st.session_state.answer_service = build_answer_service(
            components["config"],
            cfg,
            search_service=get_search_service(components),
            llm_client=OpenAICompatibleClient(cfg),
            metadata_db=components["metadata_db"],
        )
        st.session_state.answer_sig = signature
    return st.session_state.answer_service


def get_retrieval_eval_service(components: dict):
    """Human-judged retrieval benchmark (omnifile.modules.benchmark.application),
    over the PRODUCT search service + metadata store -- so it evaluates exactly
    what Search/Ask would retrieve. Separate from the BEIR benchmark in
    omnifile.modules.benchmark.service (public-dataset, auto-scored); this one
    scores a human's own corpus against human relevance judgments. Cached per
    session so a rebuilt search_service (after re-index) is picked up.
    """
    search_service = get_search_service(components)
    if (st.session_state.get("retrieval_eval_service") is None
            or st.session_state.get("retrieval_eval_search_service") is not search_service):
        from omnifile.modules.benchmark.application.factory import build_benchmark_service

        st.session_state.retrieval_eval_service = build_benchmark_service(
            search_service, components["metadata_db"]
        )
        st.session_state.retrieval_eval_search_service = search_service
    return st.session_state.retrieval_eval_service


def get_organization_agent(components: dict):
    """Folder-organization agent over the PRODUCT stores + current LLM settings.

    Cached per session; reuses metadata_db and the same LLM the Ask page uses.
    """
    from omnifile.modules.agentic.application.factory import build_organization_agent
    from omnifile.modules.generation.infrastructure.openai_compatible import (
        OpenAICompatibleClient,
    )

    if st.session_state.get("org_agent") is None:
        cfg = generation_config()
        llm = OpenAICompatibleClient(cfg) if (cfg.api_key or "").strip() else None
        st.session_state.org_agent = build_organization_agent(
            components["config"],
            llm_client=llm,
            metadata_db=components["metadata_db"],
        )
    return st.session_state.org_agent


def index_stats(components: dict) -> dict:
    """Doc/chunk/vector counts from the existing stores; safe if the DB is down."""
    try:
        chunks = components["chunk_store"].get_all()
        return {
            "documents": len({c.job_id for c in chunks}),
            "chunks": len(chunks),
            "vectors": components["vector_store"].size,
        }
    except Exception:  # noqa: BLE001
        return {"documents": 0, "chunks": 0, "vectors": 0}


def clear_main_index(components: dict) -> None:
    """Drop the PRODUCT store's tables and reset pgvector (fresh-start for testing)."""
    import psycopg

    from omnifile.modules.buffer.infrastructure.buffer import JobsBuffer

    with psycopg.connect(components["config"].metadata_database_url) as conn:
        # chunks FKs to metadata, so drop in that order. vectors has no FK (see
        # shared/postgres_init.py) but is dropped too for a true fresh start.
        conn.execute("DROP TABLE IF EXISTS vectors")
        conn.execute("DROP TABLE IF EXISTS chunks")
        conn.execute("DROP TABLE IF EXISTS metadata")
        conn.commit()
    # Recreate empty tables so the next read/write doesn't error.
    components["metadata_db"]._ensure_schema()
    components["chunk_store"]._ensure_schema()
    components["vector_store"]._ensure_schema()

    # Also wipe the transient job queue. Otherwise old job rows survive the
    # wipe above, and discovery's dedup check (`jobs.get_by_job_id(job_id)`)
    # keeps skipping every file it has already seen -- even though the
    # permanent data those rows pointed to is gone -- so only files whose old
    # job row happens to have been pruned actually get re-indexed.
    jobs = JobsBuffer(components["config"].metadata_database_url)  # ensures schema exists
    with jobs._conn() as conn:
        conn.execute("DELETE FROM chunks_buffer")
        conn.execute("DELETE FROM vector_buffer")
        conn.execute("DELETE FROM metadata_buffer")
        conn.execute("DELETE FROM jobs")
        conn.commit()

    reset_search_service()


# ── Chunk / image inspection (read-only) ──────────────────────────────────
_IMAGE_EXTS = ("jpg", "jpeg", "png", "gif", "bmp", "webp", "tiff")


def _db_url(components: dict) -> str:
    return components["config"].metadata_database_url


def browse_chunks(components: dict, kind: str | None = None, limit: int = 50) -> list[dict]:
    """Raw rows from the permanent chunks table (optionally filtered to
    'text' or 'image'), newest files first, for the chunk browser."""
    import psycopg
    from psycopg.rows import dict_row

    where, params = "", []
    if kind:
        where = "WHERE source_kind = %s"
        params.append(kind)
    with psycopg.connect(_db_url(components), row_factory=dict_row) as conn:
        return conn.execute(
            f"SELECT * FROM chunks {where} ORDER BY job_id, image_index, chunk_index LIMIT %s",
            (*params, limit),
        ).fetchall()


def list_images(components: dict) -> list[dict]:
    """Every indexed image with its VLM-derived text + a thumbnail path.

    Combines images embedded in documents (extracted_images) with standalone
    image files (metadata rows whose extension is an image type), each joined to
    the image chunk text the VLM produced (caption + transcription)."""
    import os

    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(_db_url(components), row_factory=dict_row) as conn:
        embedded = conn.execute(
            "SELECT * FROM extracted_images ORDER BY job_id, image_index"
        ).fetchall()
        chunk_rows = conn.execute(
            "SELECT job_id, image_index, "
            "string_agg(text, E'\n\n' ORDER BY chunk_index) AS text "
            "FROM chunks WHERE source_kind = 'image' GROUP BY job_id, image_index"
        ).fetchall()
        standalone = conn.execute(
            "SELECT job_id, name, path FROM metadata WHERE lower(extension) = ANY(%s)",
            (list(_IMAGE_EXTS),),
        ).fetchall()
        meta = {
            r["job_id"]: r
            for r in conn.execute("SELECT job_id, name, path FROM metadata").fetchall()
        }

    text_map = {(r["job_id"], r["image_index"]): r["text"] for r in chunk_rows}

    def label(row: dict) -> str:
        return row.get("name") or (
            os.path.basename(row["path"]) if row.get("path") else row["job_id"][:8]
        )

    images: list[dict] = []
    for r in embedded:
        parent = meta.get(r["job_id"], {})
        images.append({
            "kind": "embedded",
            "parent": label(parent) if parent else r["job_id"][:8],
            "page": r["page_number"],
            "image_index": r["image_index"],
            "thumb": r["image_path"],
            "status": r["status"],
            "text": text_map.get((r["job_id"], r["image_index"])),
        })
    for r in standalone:
        images.append({
            "kind": "standalone",
            "parent": label(r),
            "page": None,
            "image_index": 0,
            "thumb": r["path"],
            "status": "done" if (r["job_id"], 0) in text_map else "no searchable content",
            "text": text_map.get((r["job_id"], 0)),
        })
    return images


def thumbnail_path(components: dict, job_id: str, image_index: int) -> str | None:
    """File path to show for an image search result/citation: the scratch file
    for an embedded image, or the original file for a standalone image."""
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(_db_url(components), row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT image_path FROM extracted_images WHERE job_id = %s AND image_index = %s",
            (job_id, image_index),
        ).fetchone()
        if row and row["image_path"]:
            return row["image_path"]
        meta = conn.execute(
            "SELECT path FROM metadata WHERE job_id = %s", (job_id,)
        ).fetchone()
        return meta["path"] if meta else None


# ── LLM status / connectivity ─────────────────────────────────────────────


def llm_status() -> dict:
    provider = st.session_state.get("llm_provider", "groq")
    if provider == "ollama":
        return {"provider": "ollama", "model": st.session_state.get("ollama_model"),
                "key_ok": True, "detail": st.session_state.get("ollama_base_url")}
    key = os.environ.get("GROQ_API_KEY")
    return {"provider": "groq", "model": st.session_state.get("groq_model"),
            "key_ok": bool(key), "detail": "GROQ_API_KEY " + ("loaded" if key else "MISSING")}


def test_llm_connection() -> tuple[bool, str]:
    """Send a trivial prompt through the configured client; report ok + latency."""
    from omnifile.modules.generation.infrastructure.openai_compatible import (
        OpenAICompatibleClient,
    )
    from omnifile.modules.shared.schemas import Message, Role, TextContent

    cfg = generation_config()
    cfg.max_tokens = 8
    try:
        client = OpenAICompatibleClient(cfg)
        started = time.perf_counter()
        answer = client.generate([Message(role=Role.USER, content=[TextContent(text="ping")])])
        ms = (time.perf_counter() - started) * 1000
        reply = (answer.text or "").strip()[:60] or "(empty)"
        return True, f"OK in {ms:.0f} ms · {cfg.model} replied: {reply!r}"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"
