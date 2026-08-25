import os

import pytest

from omnifile.modules.settings_storage.contracts.settings_store import PersistedSettings
from omnifile.modules.settings_storage.infrastructure.postgres_settings import (
    PostgresSettingsStore,
)

# Same convention as test_metadata_storage.py: skip without a real database
# rather than fail, so a plain `pytest` still passes with none configured.
pytestmark = pytest.mark.skipif(
    not os.environ.get("METADATA_DATABASE_URL"),
    reason="METADATA_DATABASE_URL is not set; requires a running PostgreSQL instance",
)


@pytest.fixture
def store() -> PostgresSettingsStore:
    try:
        return PostgresSettingsStore(os.environ["METADATA_DATABASE_URL"])
    except Exception as exc:
        pytest.skip(f"PostgreSQL unavailable: {exc}")


def test_load_returns_none_before_anything_saved(store):
    # Best-effort cleanup so this test is order-independent within a run.
    with store._pool.connection() as conn:
        conn.execute("DELETE FROM app_settings")
        conn.commit()
    assert store.load() is None


def test_save_then_load_round_trips_every_field(store):
    settings = PersistedSettings(
        llm_provider="ollama",
        llm_model="llama3.1",
        llm_base_url="http://localhost:11434/v1",
        llm_temperature=0.5,
        llm_max_tokens=2048,
        llm_context_tokens=8000,
        vlm_provider="ollama",
        vlm_model="qwen2.5vl",
        vlm_base_url="http://localhost:11434/v1",
        embedding_provider="ollama",
        embedding_model="nomic-embed-text",
        embedding_dimension=768,
        ollama_base_url="http://localhost:11434",
        default_top_k=15,
        search_mode="sparse",
        reranking_enabled=False,
    )
    store.save(settings)

    loaded = store.load()
    assert loaded == settings
    assert loaded.embedding_dimension == 768


def test_save_is_upsert_not_insert(store):
    store.save(PersistedSettings(llm_provider="groq", llm_model="a"))
    store.save(PersistedSettings(llm_provider="ollama", llm_model="b"))

    loaded = store.load()
    assert loaded.llm_provider == "ollama"
    assert loaded.llm_model == "b"

    with store._pool.connection() as conn:
        count = conn.execute("SELECT count(*) AS n FROM app_settings").fetchone()["n"]
    assert count == 1
