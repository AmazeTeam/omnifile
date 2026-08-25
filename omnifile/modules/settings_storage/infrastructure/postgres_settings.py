from __future__ import annotations

from datetime import datetime, timezone

from omnifile.modules.settings_storage.contracts.settings_store import (
    ISettingsStore,
    PersistedSettings,
)
from omnifile.modules.shared.db_pool import get_pool
from omnifile.modules.shared.postgres_init import SETTINGS_TABLE


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class PostgresSettingsStore(ISettingsStore):
    """PostgreSQL adapter -- one row (id=1), upserted in place. Same
    _ensure_schema-on-connect pattern as every other Postgres adapter in this
    codebase (see CLAUDE.md: schema is created on connect, CREATE TABLE IF
    NOT EXISTS)."""

    def __init__(self, database_url: str):
        self.database_url = database_url
        self._pool = get_pool(database_url)
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        with self._pool.connection() as conn:
            conn.execute(SETTINGS_TABLE)
            # CREATE TABLE IF NOT EXISTS cannot add a column to an
            # already-existing table (see CLAUDE.md's documented gotcha) --
            # embedding_dimension was added after this table shipped, so an
            # existing install needs this explicit migration or `load()`
            # below fails with "column does not exist".
            conn.execute(
                "ALTER TABLE app_settings ADD COLUMN IF NOT EXISTS "
                "embedding_dimension INTEGER"
            )
            # Same gotcha, same fix, for search_mode/reranking_enabled --
            # CREATE TABLE IF NOT EXISTS above only shapes a fresh install.
            conn.execute(
                "ALTER TABLE app_settings ADD COLUMN IF NOT EXISTS search_mode TEXT"
            )
            conn.execute(
                "ALTER TABLE app_settings ADD COLUMN IF NOT EXISTS "
                "reranking_enabled BOOLEAN"
            )
            conn.commit()

    def load(self) -> PersistedSettings | None:
        with self._pool.connection() as conn:
            row = conn.execute("SELECT * FROM app_settings WHERE id = 1").fetchone()
        if row is None:
            return None
        return PersistedSettings(
            llm_provider=row["llm_provider"],
            llm_model=row["llm_model"],
            llm_base_url=row["llm_base_url"],
            llm_temperature=row["llm_temperature"],
            llm_max_tokens=row["llm_max_tokens"],
            llm_context_tokens=row["llm_context_tokens"],
            vlm_provider=row["vlm_provider"],
            vlm_model=row["vlm_model"],
            vlm_base_url=row["vlm_base_url"],
            embedding_provider=row["embedding_provider"],
            embedding_model=row["embedding_model"],
            embedding_dimension=row["embedding_dimension"],
            ollama_base_url=row["ollama_base_url"],
            default_top_k=row["default_top_k"],
            search_mode=row["search_mode"],
            reranking_enabled=row["reranking_enabled"],
        )

    def save(self, settings: PersistedSettings) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (
                    id, llm_provider, llm_model, llm_base_url, llm_temperature,
                    llm_max_tokens, llm_context_tokens,
                    vlm_provider, vlm_model, vlm_base_url,
                    embedding_provider, embedding_model, embedding_dimension,
                    ollama_base_url, default_top_k, search_mode, reranking_enabled,
                    updated_at
                )
                VALUES (
                    1, %(llm_provider)s, %(llm_model)s, %(llm_base_url)s, %(llm_temperature)s,
                    %(llm_max_tokens)s, %(llm_context_tokens)s,
                    %(vlm_provider)s, %(vlm_model)s, %(vlm_base_url)s,
                    %(embedding_provider)s, %(embedding_model)s, %(embedding_dimension)s,
                    %(ollama_base_url)s, %(default_top_k)s, %(search_mode)s, %(reranking_enabled)s,
                    %(updated_at)s
                )
                ON CONFLICT (id) DO UPDATE SET
                    llm_provider = EXCLUDED.llm_provider,
                    llm_model = EXCLUDED.llm_model,
                    llm_base_url = EXCLUDED.llm_base_url,
                    llm_temperature = EXCLUDED.llm_temperature,
                    llm_max_tokens = EXCLUDED.llm_max_tokens,
                    llm_context_tokens = EXCLUDED.llm_context_tokens,
                    vlm_provider = EXCLUDED.vlm_provider,
                    vlm_model = EXCLUDED.vlm_model,
                    vlm_base_url = EXCLUDED.vlm_base_url,
                    embedding_provider = EXCLUDED.embedding_provider,
                    embedding_model = EXCLUDED.embedding_model,
                    embedding_dimension = EXCLUDED.embedding_dimension,
                    ollama_base_url = EXCLUDED.ollama_base_url,
                    default_top_k = EXCLUDED.default_top_k,
                    search_mode = EXCLUDED.search_mode,
                    reranking_enabled = EXCLUDED.reranking_enabled,
                    updated_at = EXCLUDED.updated_at
                """,
                {
                    "llm_provider": settings.llm_provider,
                    "llm_model": settings.llm_model,
                    "llm_base_url": settings.llm_base_url,
                    "llm_temperature": settings.llm_temperature,
                    "llm_max_tokens": settings.llm_max_tokens,
                    "llm_context_tokens": settings.llm_context_tokens,
                    "vlm_provider": settings.vlm_provider,
                    "vlm_model": settings.vlm_model,
                    "vlm_base_url": settings.vlm_base_url,
                    "embedding_provider": settings.embedding_provider,
                    "embedding_model": settings.embedding_model,
                    "embedding_dimension": settings.embedding_dimension,
                    "ollama_base_url": settings.ollama_base_url,
                    "default_top_k": settings.default_top_k,
                    "search_mode": settings.search_mode,
                    "reranking_enabled": settings.reranking_enabled,
                    "updated_at": _utc_now(),
                },
            )
            conn.commit()
