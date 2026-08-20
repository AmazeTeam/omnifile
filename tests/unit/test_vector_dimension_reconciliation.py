"""Boot-time embedding-dimension reconciliation (apps/api/main.py).

Covers the real bug this closes: a live /settings/embedding change (or any
future path) that updates the persisted embedding provider/model without the
`vectors` table ever being resized to match. Before this existed, boot always
trusted whichever dimension the table physically was, silently building an
embedder+vector_store pair that disagreed with the persisted settings --
GET /search worked (it reads app.state.search_service fresh), POST /ask
silently found nothing (a stale AnswerService reference), and the actual
cause was invisible without reading a stack trace three layers down.

Requires a running PostgreSQL + pgvector instance: same convention as
test_settings_persistence.py.
"""
from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("METADATA_DATABASE_URL"),
    reason="METADATA_DATABASE_URL is not set; requires a running PostgreSQL instance",
)


@pytest.fixture
def database_url() -> str:
    return os.environ["METADATA_DATABASE_URL"]


@pytest.fixture(autouse=True)
def _clean_vectors_table(database_url):
    """This module needs EXCLUSIVE control of the vectors table's schema
    (changing its dimension is the whole point), unlike every other
    pgvector-backed test module, which only ever adds/removes its own rows
    (see test_retrieval.py's DIM comment) -- so dropping the table outright
    is only safe when it's empty or absent to begin with.

    Real, in-use rows are a hard stop, not just a "don't drop": METADATA_
    DATABASE_URL is developer-set and can legitimately point at a database a
    real backend process is currently serving (confirmed the hard way --
    running the full suite against a live-in-use omnifile_test wiped its
    vectors table and required a real re-index to recover). Skip loudly
    instead of touching it."""
    import psycopg

    def _existing_row_count() -> int:
        try:
            with psycopg.connect(database_url) as conn:
                exists = conn.execute("SELECT to_regclass('public.vectors')").fetchone()[0]
                if exists is None:
                    return 0
                return conn.execute("SELECT COUNT(*) FROM vectors").fetchone()[0]
        except Exception:  # noqa: BLE001 - treat "can't tell" as "not safe"
            return -1

    def _drop():
        with psycopg.connect(database_url) as conn:
            conn.execute("DROP TABLE IF EXISTS vectors")
            conn.commit()

    count = _existing_row_count()
    if count != 0:
        pytest.skip(
            "vectors table has real data (or its state couldn't be verified) -- "
            "point METADATA_DATABASE_URL at an empty/scratch database to run "
            "this module, never one a real backend might be serving."
        )

    _drop()
    yield
    _drop()


def _make_table(database_url: str, dimension: int) -> None:
    import psycopg

    from omnifile.modules.shared.postgres_init import VECTOR_EXTENSION, vectors_table

    with psycopg.connect(database_url) as conn:
        conn.execute(VECTOR_EXTENSION)
        conn.execute(vectors_table(dimension))
        conn.commit()


def _insert_dummy_vector(database_url: str, dimension: int, vector_id: int = 1) -> None:
    import psycopg

    with psycopg.connect(database_url) as conn:
        conn.execute(
            "INSERT INTO vectors (vector_id, embedding) VALUES (%s, %s)",
            (vector_id, [0.1] * dimension),
        )
        conn.commit()


def test_no_table_yet_falls_through_to_embedder_probe(database_url):
    from omnifile.apps.api.main import _resolve_vector_dimension

    class FakeEmbedder:
        def embed(self, chunks, job_id):
            class R:
                vector = [0.0] * 42

            return [R()]

    dim = _resolve_vector_dimension(
        database_url, "some-model", embedder=FakeEmbedder(), persisted_dimension=None
    )
    assert dim == 42


def test_table_dimension_wins_when_no_persisted_value_to_compare(database_url):
    from omnifile.apps.api.main import _resolve_vector_dimension

    _make_table(database_url, 384)
    dim = _resolve_vector_dimension(database_url, "some-model", persisted_dimension=None)
    assert dim == 384


def test_matching_table_and_persisted_dimension_is_a_no_op(database_url):
    from omnifile.apps.api.main import _resolve_vector_dimension

    _make_table(database_url, 384)
    dim = _resolve_vector_dimension(database_url, "some-model", persisted_dimension=384)
    assert dim == 384


def test_drift_on_empty_table_self_heals_to_the_persisted_dimension(database_url):
    from omnifile.apps.api.main import _resolve_vector_dimension

    _make_table(database_url, 768)  # stale from a prior config
    dim = _resolve_vector_dimension(database_url, "some-model", persisted_dimension=384)
    assert dim == 384

    # The table itself was actually resized, not just the return value --
    # confirming this is a real fix, not a value that would mismatch on the
    # very next PgVectorStore construction.
    import psycopg

    with psycopg.connect(database_url) as conn:
        row = conn.execute(
            "SELECT format_type(a.atttypid, a.atttypmod) AS t FROM pg_attribute a "
            "WHERE a.attrelid = 'vectors'::regclass AND a.attname = 'embedding'"
        ).fetchone()
    assert row[0] == "vector(384)"


def test_drift_on_non_empty_table_refuses_to_start(database_url):
    from omnifile.apps.api.main import EmbeddingDimensionDrift, _resolve_vector_dimension

    _make_table(database_url, 768)
    _insert_dummy_vector(database_url, 768)

    with pytest.raises(EmbeddingDimensionDrift):
        _resolve_vector_dimension(database_url, "some-model", persisted_dimension=384)

    # Refusing to start must not have touched the real data.
    import psycopg

    with psycopg.connect(database_url) as conn:
        row = conn.execute(
            "SELECT format_type(a.atttypid, a.atttypmod) AS t FROM pg_attribute a "
            "WHERE a.attrelid = 'vectors'::regclass AND a.attname = 'embedding'"
        ).fetchone()
        count = conn.execute("SELECT COUNT(*) AS n FROM vectors").fetchone()[0]
    assert row[0] == "vector(768)"
    assert count == 1
