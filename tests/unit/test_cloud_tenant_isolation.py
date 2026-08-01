"""Milestone 2 acceptance test (ADR 0002): two users, two tenant databases,
proving cross-user access is structurally blocked -- not just empirically
absent -- across documents, chunks, vectors, search results, and Ask context.

Uses the exact same shared-core factories desktop uses
(build_text_indexing_engine / build_search_service / build_answer_service,
all unchanged) via TenantServiceRegistry -- the only thing that differs
between "users" here is which database their services were built against.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Iterator

import pytest

pytest.importorskip("authlib")  # apps/api_cloud imports authlib at module load

import psycopg  # noqa: E402

from omnifile.apps.api_cloud.tenant_db import _swap_db, tenant_db_name  # noqa: E402
from omnifile.apps.api_cloud.tenant_services import TenantServiceRegistry  # noqa: E402
from omnifile.modules.generation.contracts.llm_client import LLMClient  # noqa: E402
from omnifile.modules.shared.schemas import (  # noqa: E402
    Answer,
    Delta,
    LLMCapabilities,
    Query,
)

# No credentials in source. Same CLOUD_DATABASE_URL as the other cloud
# tests -- this one additionally needs CREATEDB privilege on that server to
# provision the two tenant databases it creates and drops.
pytestmark = pytest.mark.skipif(
    not os.environ.get("CLOUD_DATABASE_URL"),
    reason="CLOUD_DATABASE_URL is not set; requires a running PostgreSQL instance",
)


class FakeLLM(LLMClient):
    """Echoes a fixed answer; records the messages it was given so the test
    can inspect exactly what context it was handed -- no network/API key
    needed to prove Ask-level isolation."""

    def __init__(self) -> None:
        self.seen_messages = None

    @property
    def capabilities(self) -> LLMCapabilities:
        return LLMCapabilities(max_context=6000)

    def generate(self, messages) -> Answer:
        self.seen_messages = messages
        return Answer(text="fake answer", finish_reason="stop")

    def stream(self, messages) -> Iterator[Delta]:
        self.seen_messages = messages
        yield Delta(text="fake answer")


@pytest.fixture
def registry() -> TenantServiceRegistry:
    return TenantServiceRegistry(os.environ["CLOUD_DATABASE_URL"])


@pytest.fixture
def user_a() -> str:
    return f"tenant-a-{uuid.uuid4()}"


@pytest.fixture
def user_b() -> str:
    return f"tenant-b-{uuid.uuid4()}"


@pytest.fixture(autouse=True)
def cleanup_tenant_databases(user_a: str, user_b: str) -> Iterator[None]:
    yield
    base_url = os.environ["CLOUD_DATABASE_URL"]
    maintenance_url = _swap_db(base_url, "postgres")
    with psycopg.connect(maintenance_url, autocommit=True) as conn:
        for user_id in (user_a, user_b):
            name = tenant_db_name(user_id)
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (name,),
            )
            conn.execute(f'DROP DATABASE IF EXISTS "{name}"')


def _write_doc(tmp_path: Path, name: str, marker: str) -> Path:
    folder = tmp_path / name
    folder.mkdir()
    (folder / f"{name}.txt").write_text(
        f"This document belongs only to {name}. Unique marker: {marker}.",
        encoding="utf-8",
    )
    return folder


def test_two_tenants_get_separate_databases(
    registry: TenantServiceRegistry, user_a: str, user_b: str
) -> None:
    services_a = registry.get(user_a)
    services_b = registry.get(user_b)

    assert (
        services_a.worker_config.metadata_database_url
        != services_b.worker_config.metadata_database_url
    )


def test_search_results_never_cross_tenants(
    registry: TenantServiceRegistry, user_a: str, user_b: str, tmp_path: Path
) -> None:
    marker_a, marker_b = "ALPHA_MARKER_998", "BRAVO_MARKER_552"
    folder_a = _write_doc(tmp_path, "alice_doc", marker_a)
    folder_b = _write_doc(tmp_path, "bob_doc", marker_b)

    services_a = registry.get(user_a)
    services_b = registry.get(user_b)

    services_a.indexing_engine.run_blocking(folder_a)
    services_b.indexing_engine.run_blocking(folder_b)
    services_a.search_service.refresh()
    services_b.search_service.refresh()

    # Each tenant searching for the OTHER tenant's exact unique marker must
    # never see that marker's text -- proves isolation is structural (a
    # different database connection), not just "we didn't ask for it".
    results_a_for_b_marker = services_a.search_service.search(
        Query(text=marker_b, top_k=10)
    )
    results_b_for_a_marker = services_b.search_service.search(
        Query(text=marker_a, top_k=10)
    )

    assert not any(marker_b in r.text for r in results_a_for_b_marker)
    assert not any(marker_a in r.text for r in results_b_for_a_marker)

    # Sanity check the positive case too -- each tenant CAN find their own content.
    own_results_a = services_a.search_service.search(Query(text=marker_a, top_k=10))
    own_results_b = services_b.search_service.search(Query(text=marker_b, top_k=10))
    assert any(marker_a in r.text for r in own_results_a)
    assert any(marker_b in r.text for r in own_results_b)


def test_ask_context_never_crosses_tenants(
    registry: TenantServiceRegistry, user_a: str, user_b: str, tmp_path: Path
) -> None:
    marker_a, marker_b = "CHARLIE_MARKER_413", "DELTA_MARKER_271"
    folder_a = _write_doc(tmp_path, "alice_doc2", marker_a)
    folder_b = _write_doc(tmp_path, "bob_doc2", marker_b)

    services_a = registry.get(user_a)
    services_b = registry.get(user_b)

    services_a.indexing_engine.run_blocking(folder_a)
    services_b.indexing_engine.run_blocking(folder_b)
    services_a.search_service.refresh()
    services_b.search_service.refresh()

    # AnswerService reuses whatever search_service it was built with -- since
    # that's the tenant-scoped one from the registry, Ask's context is
    # isolated by construction, the same way Search's is. Fake LLM: no
    # network/API key needed, and it lets the test inspect exactly what
    # context the model would have seen.
    fake_llm_a = FakeLLM()
    from omnifile.modules.generation.application.answer_service import AnswerService
    from omnifile.modules.metadata_storage.infrastructure.postgres import (
        PostgresMetadataDB,
    )

    answer_service_a = AnswerService(
        search_service=services_a.search_service,
        llm_client=fake_llm_a,
        metadata_db=PostgresMetadataDB(services_a.worker_config.metadata_database_url),
    )

    answer_service_a.answer(f"What does the document say about {marker_a}?", top_k=5)

    assert fake_llm_a.seen_messages is not None
    context_text = str(fake_llm_a.seen_messages)
    assert marker_b not in context_text
