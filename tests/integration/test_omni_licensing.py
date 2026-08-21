"""Omni balance + license redemption: concurrency, retry-idempotency, and
no-partial-consumption, end to end through EmbeddingWorker/StorageWorker.

Requires a running PostgreSQL instance: set METADATA_DATABASE_URL (same
convention as tests/unit/test_metadata_storage.py). Skipped otherwise.
"""
from __future__ import annotations

import os
import threading
import uuid

import psycopg
import pytest

from omnifile.config.omni import OmniPricingConfig
from omnifile.config.worker import WorkerConfig
from omnifile.modules.buffer.infrastructure.buffer import (
    ChunksBuffer,
    JobsBuffer,
    MetadataBuffer,
    VectorBuffer,
)
from omnifile.modules.licensing.contracts.license_store import LicenseAlreadyRedeemedError
from omnifile.modules.licensing.infrastructure.postgres_license_store import (
    PostgresLicenseStore,
)
from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
from omnifile.modules.shared.schemas import EmbeddingResult, JobStatus, MetadataRecord
from omnifile.modules.storage.infrastructure.vectore_store_repo import PgVectorStore
from omnifile.modules.text_indexing.application.stage_workers import (
    EmbeddingWorker,
    StorageWorker,
    chunk_vector_id,
)
from tests.unit.test_retrieval import InMemoryChunkStore

pytestmark = pytest.mark.skipif(
    not os.environ.get("METADATA_DATABASE_URL"),
    reason="METADATA_DATABASE_URL is not set; requires a running PostgreSQL instance",
)

DIM = 384


class InMemoryMetadataDB(MetadataDB):
    def __init__(self) -> None:
        self.basic: dict[str, object] = {}

    def upsert_basic(self, job_id, metadata) -> None:
        self.basic[job_id] = metadata

    def upsert_inferred(self, job_id, metadata) -> None:
        pass

    def exists(self, job_id: str) -> bool:
        return job_id in self.basic

    def get_by_job_id(self, job_id: str) -> MetadataRecord | None:
        return None

    def delete_by_job_id(self, job_id: str) -> bool:
        return self.basic.pop(job_id, None) is not None

    def list_job_ids_by_path_prefix(self, prefix: str) -> list[str]:
        return list(self.basic)


class FakeEmbedder:
    """Returns a deterministic unit vector per chunk; optionally raises on
    its first N calls to simulate a transient embedding failure."""

    def __init__(self, fail_times: int = 0) -> None:
        self._fail_times = fail_times
        self.calls = 0

    def embed(self, payload, job_id):
        self.calls += 1
        if self.calls <= self._fail_times:
            raise RuntimeError("simulated embedding failure")
        return [
            EmbeddingResult(vector=[1.0] * DIM, job_id=job_id, chunk_id=item["chunk_id"])
            for item in payload
        ]


@pytest.fixture
def db_url() -> str:
    return os.environ["METADATA_DATABASE_URL"]


@pytest.fixture
def store(db_url) -> PostgresLicenseStore:
    return PostgresLicenseStore(db_url)


@pytest.fixture
def pricing() -> OmniPricingConfig:
    return OmniPricingConfig(chunk_cost=1, image_cost=2)


@pytest.fixture
def clean_balance(db_url):
    """omni_balance is a SINGLETON row shared by the whole test database --
    snapshot it, reset to zero for the test, restore afterward. Same
    isolation concern tests/unit/test_buffer.py's job_ids fixture documents,
    just for a running total instead of per-row records."""
    with psycopg.connect(db_url) as conn:
        prev = conn.execute(
            "SELECT omni_limit, omnis_consumed FROM omni_balance WHERE id = 'singleton'"
        ).fetchone()
        conn.execute(
            "UPDATE omni_balance SET omni_limit = 0, omnis_consumed = 0 WHERE id = 'singleton'"
        )
        conn.commit()
    yield
    with psycopg.connect(db_url) as conn:
        if prev is not None:
            conn.execute(
                "UPDATE omni_balance SET omni_limit = %s, omnis_consumed = %s WHERE id = 'singleton'",
                prev,
            )
        conn.commit()


@pytest.fixture
def credit(store: PostgresLicenseStore):
    """Top up the balance by a fixed amount under a throwaway license_id."""

    def _credit(amount: int) -> None:
        store.redeem(f"lic-{uuid.uuid4()}", amount)

    return _credit


@pytest.fixture
def job_ids(db_url):
    created: list[str] = []

    def make() -> str:
        job_id = f"job-omni-{uuid.uuid4()}"
        created.append(job_id)
        return job_id

    yield make
    jobs = JobsBuffer(db_url)
    for job_id in created:
        jobs.delete_by_job_id(job_id)


# ── Redemption ────────────────────────────────────────────────────────────


def test_redeem_credits_the_balance(store, clean_balance):
    license_id = f"lic-{uuid.uuid4()}"
    balance = store.redeem(license_id, 100)
    assert balance.omni_limit == 100
    assert balance.omnis_consumed == 0
    assert balance.remaining == 100


def test_redeeming_the_same_key_twice_is_rejected_and_not_double_credited(store, clean_balance):
    # license_redemptions is keyed by license_id and NEVER cleaned up (a
    # key, once redeemed, must never be redeemable again -- see
    # PostgresLicenseStore.redeem's docstring), so this must be unique per
    # test run, not a fixed literal, or a second run of the suite against
    # the same database would find it already redeemed.
    license_id = f"lic-{uuid.uuid4()}"
    store.redeem(license_id, 100)

    with pytest.raises(LicenseAlreadyRedeemedError):
        store.redeem(license_id, 100)

    assert store.get_balance().omni_limit == 100  # not 200


# ── Reservation ───────────────────────────────────────────────────────────


def test_ensure_reserved_within_budget_succeeds(store, clean_balance, credit, job_ids):
    credit(100)
    job_id = job_ids()
    assert store.ensure_reserved(job_id, chunk_count=40, image_count=5, omnis=50) is True
    assert store.get_balance().remaining == 50


def test_exact_allowance_is_allowed(store, clean_balance, credit, job_ids):
    credit(10)
    job_id = job_ids()
    assert store.ensure_reserved(job_id, chunk_count=10, image_count=0, omnis=10) is True
    assert store.get_balance().remaining == 0


def test_insufficient_allowance_charges_nothing(store, clean_balance, credit, job_ids):
    credit(10)
    job_id = job_ids()
    assert store.ensure_reserved(job_id, chunk_count=11, image_count=0, omnis=11) is False
    assert store.get_balance().remaining == 10
    assert store.get_usage_by_jobs([job_id]) == []


def test_ensure_reserved_is_idempotent_per_job(store, clean_balance, credit, job_ids):
    credit(100)
    job_id = job_ids()
    assert store.ensure_reserved(job_id, 10, 0, 10) is True
    assert store.ensure_reserved(job_id, 10, 0, 10) is True  # not charged again
    assert store.get_balance().omnis_consumed == 10


def test_refund_then_reserve_charges_again_exactly_once(store, clean_balance, credit, job_ids):
    credit(100)
    job_id = job_ids()
    store.ensure_reserved(job_id, 10, 0, 10)
    store.refund(job_id)
    assert store.get_balance().omnis_consumed == 0
    assert store.get_usage_by_jobs([job_id]) == []

    store.ensure_reserved(job_id, 10, 0, 10)
    assert store.get_balance().omnis_consumed == 10


def test_concurrent_reservations_cannot_collectively_overspend(store, clean_balance, credit, job_ids):
    """Two jobs whose combined cost exceeds the balance -- exactly one must
    win, and consumed must never exceed the limit (task §12)."""
    credit(100)
    job_a, job_b = job_ids(), job_ids()
    results: dict[str, bool] = {}

    def reserve(job_id: str, cost: int) -> None:
        results[job_id] = store.ensure_reserved(job_id, cost, 0, cost)

    t1 = threading.Thread(target=reserve, args=(job_a, 80))
    t2 = threading.Thread(target=reserve, args=(job_b, 70))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert sorted(results.values()) == [False, True]
    balance = store.get_balance()
    assert balance.omnis_consumed <= balance.omni_limit
    assert balance.omnis_consumed in (70, 80)


# ── End-to-end through the pipeline stages ─────────────────────────────────


@pytest.fixture
def pipeline_env(db_url, store, pricing, tmp_path):
    job_id = f"job-omni-pipeline-{uuid.uuid4()}"
    jobs = JobsBuffer(db_url)
    metadata_buffer = MetadataBuffer(db_url)
    chunks_buffer = ChunksBuffer(db_url)
    vector_buffer = VectorBuffer(db_url)

    file_path = tmp_path / "doc.txt"
    jobs.save({"job_id": job_id, "file_path": str(file_path),
               "status": JobStatus.QUEUED_EMBED.value})
    metadata_buffer.save({"job_id": job_id, "path": str(file_path),
                          "name": "doc", "extension": "txt"})
    # Two text chunks -> cost = 2 * chunk_cost (1) = 2 Omnis.
    for index in range(2):
        chunks_buffer.save({"job_id": job_id, "chunk_index": index,
                            "text": f"chunk {index}", "start_offset": 0, "end_offset": 10})

    metadata_db = InMemoryMetadataDB()
    chunk_store = InMemoryChunkStore()
    vector_store = PgVectorStore(dimension=DIM, database_url=db_url)
    worker_config = WorkerConfig(metadata_database_url=db_url)

    def make_workers(embedder):
        embed_worker = EmbeddingWorker(
            jobs, chunks_buffer, vector_buffer, embedder, worker_config,
            license_store=store, pricing=pricing,
        )
        storage_worker = StorageWorker(
            jobs, metadata_buffer, chunks_buffer, vector_buffer,
            metadata_db, chunk_store, vector_store, worker_config,
            license_store=store, pricing=pricing,
        )
        return embed_worker, storage_worker

    yield {
        "job_id": job_id, "jobs": jobs, "chunk_store": chunk_store,
        "vector_store": vector_store, "make_workers": make_workers,
    }

    owned = [chunk_vector_id(job_id, -1, i) for i in range(2)]
    import numpy as np
    vector_store.remove(np.array(owned, dtype=np.int64))
    jobs.delete_by_job_id(job_id)


def test_insufficient_balance_blocks_indexing_with_no_partial_consumption(
    pipeline_env, store, clean_balance, credit
):
    """Task §5: remaining < cost -> job never reaches DONE, and nothing it
    would have produced lands in the permanent chunk/vector stores."""
    credit(1)  # cost is 2 (two text chunks); not enough
    job_id = pipeline_env["job_id"]
    embed_worker, storage_worker = pipeline_env["make_workers"](FakeEmbedder())

    assert embed_worker.run_once() is True
    job_row = pipeline_env["jobs"].get_by_job_id(job_id)[0]
    assert job_row["status"] == JobStatus.FAILED.value
    assert job_row["error_code"] == "ERR_INSUFFICIENT_OMNI_ALLOWANCE"

    assert pipeline_env["chunk_store"].get_all() == []
    assert store.get_balance().omnis_consumed == 0
    assert store.get_usage_by_jobs([job_id]) == []


def test_successful_index_charges_exactly_once(pipeline_env, store, clean_balance, credit):
    credit(10)
    job_id = pipeline_env["job_id"]
    embed_worker, storage_worker = pipeline_env["make_workers"](FakeEmbedder())

    assert embed_worker.run_once() is True
    assert storage_worker.run_once() is True

    job_row = pipeline_env["jobs"].get_by_job_id(job_id)[0]
    assert job_row["status"] == JobStatus.DONE.value
    assert store.get_balance().omnis_consumed == 2
    usage = store.get_usage_by_jobs([job_id])
    assert len(usage) == 1
    assert usage[0].omnis_charged == 2


def test_failed_then_retried_then_succeeded_charges_once(
    pipeline_env, store, clean_balance, credit
):
    """Task §6: indexing fails twice, succeeds on the third attempt -- the
    Omni cost must be charged exactly once, not three times."""
    credit(10)
    job_id = pipeline_env["job_id"]
    jobs = pipeline_env["jobs"]

    # Attempt 1: embedding fails (simulated) -> refunded.
    embed_worker, _ = pipeline_env["make_workers"](FakeEmbedder(fail_times=1))
    assert embed_worker.run_once() is True
    assert jobs.get_by_job_id(job_id)[0]["status"] == JobStatus.FAILED.value
    assert store.get_balance().omnis_consumed == 0

    # Housekeeping would requeue a retryable embedding failure to
    # QUEUED_EMBED; simulate that directly rather than depending on the
    # scheduler being involved in this test.
    jobs.update_status(job_id, JobStatus.QUEUED_EMBED.value)

    # Attempt 2: fails again -> refunded again.
    embed_worker, _ = pipeline_env["make_workers"](FakeEmbedder(fail_times=1))
    assert embed_worker.run_once() is True
    assert jobs.get_by_job_id(job_id)[0]["status"] == JobStatus.FAILED.value
    assert store.get_balance().omnis_consumed == 0

    jobs.update_status(job_id, JobStatus.QUEUED_EMBED.value)

    # Attempt 3: succeeds all the way through.
    embed_worker, storage_worker = pipeline_env["make_workers"](FakeEmbedder())
    assert embed_worker.run_once() is True
    assert storage_worker.run_once() is True

    assert jobs.get_by_job_id(job_id)[0]["status"] == JobStatus.DONE.value
    assert store.get_balance().omnis_consumed == 2
    assert len(store.get_usage_by_jobs([job_id])) == 1


# ── API route (POST /license/activate) ──────────────────────────────────
# Exercises the actual HTTP layer, not just the store -- this is where the
# real bug was: the route returned 200 with an unchanged balance on a
# repeat redemption, which the frontend rendered as a second "success"
# toast instead of the error it actually was.


@pytest.fixture
def signed_test_key():
    """A freshly-signed, freshly-generated-keypair license key, so this test
    never depends on whatever OMNI_LICENSE_PUBLIC_KEY happens to be
    configured in the environment it runs in."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
        PublicFormat,
    )

    from omnifile.modules.licensing.domain.license_key import sign_license_key

    private_key = Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
    ).decode("utf-8")
    public_pem = private_key.public_key().public_bytes(
        Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
    ).decode("utf-8")

    license_id = f"lic-route-{uuid.uuid4()}"
    key = sign_license_key(license_id, 500, private_pem)
    return {"key": key, "public_pem": public_pem, "license_id": license_id}


def test_activate_route_rejects_a_second_redemption_of_the_same_key(
    store, clean_balance, signed_test_key
):
    """Route-only test: mounts JUST the licensing router on a bare FastAPI
    app, with app.state wired directly to this file's own `store`/pricing --
    deliberately NOT `omnifile.apps.api.main.app`. That app's lifespan
    builds a real, always-polling TextIndexingEngine against
    METADATA_DATABASE_URL; a TestClient around it starts those worker
    threads for real and they are never torn down after the `with` block
    (main.py's lifespan has no shutdown code), so they keep claiming jobs
    other tests in this same run enqueue afterwards -- confirmed live: this
    caused ERR_INSUFFICIENT_OMNI_ALLOWANCE failures across unrelated
    pipeline tests two files over. Exercising the route only needs the
    router + Depends(get_license_store)/Depends(get_omni_pricing), both of
    which just read request.app.state -- no lifespan required at all.
    """
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from omnifile.apps.api.routes.licensing import router as licensing_router

    app = FastAPI()
    app.include_router(licensing_router)
    app.state.license_store = store
    app.state.omni_pricing = OmniPricingConfig(license_public_key=signed_test_key["public_pem"])

    with TestClient(app) as client:
        first = client.post("/license/activate", json={"key": signed_test_key["key"]})
        assert first.status_code == 200
        assert first.json()["omniLimit"] == 500

        second = client.post("/license/activate", json={"key": signed_test_key["key"]})
        assert second.status_code == 409
        assert "already" in second.json()["detail"].lower()

        # Balance must still reflect exactly one redemption, not zero (a
        # naive "reject and roll back nothing" bug could still have left it
        # at 500 -- this pins the actual number, not just the status code).
        status = client.get("/license/status")
        assert status.json()["omniLimit"] == 500
