"""PostgresLicenseStore -- the Omni balance + usage ledger. Requires a real
PostgreSQL instance: same convention as test_settings_persistence.py."""
from __future__ import annotations

import os

import pytest

from omnifile.modules.licensing.contracts.license_store import LicenseAlreadyRedeemedError
from omnifile.modules.licensing.infrastructure.postgres_license_store import (
    PostgresLicenseStore,
)

pytestmark = pytest.mark.skipif(
    not os.environ.get("METADATA_DATABASE_URL"),
    reason="METADATA_DATABASE_URL is not set; requires a running PostgreSQL instance",
)


@pytest.fixture
def store() -> PostgresLicenseStore:
    try:
        s = PostgresLicenseStore(os.environ["METADATA_DATABASE_URL"])
    except Exception as exc:
        pytest.skip(f"PostgreSQL unavailable: {exc}")
    # Clean slate -- order-independent within a run, same reasoning
    # test_settings_persistence.py gives for its own DELETE.
    with s._conn() as conn:
        conn.execute("DELETE FROM omni_usage")
        conn.execute("DELETE FROM license_redemptions")
        conn.execute("DELETE FROM omni_balance")
        conn.commit()
    return s


def test_redeem_self_heals_a_missing_balance_row(store):
    """The real bug this guards: redeem() used to assume the omni_balance
    singleton row always exists. This store re-seeds it at construction
    (_ensure_schema), but it's built once as a long-lived singleton
    (apps/api/main.py) -- if the row is ever deleted afterward (confirmed
    live against a real backend), the old plain UPDATE matched nothing and
    the very next SELECT crashed with a bare NoneType subscript error
    instead of a real balance. The fixture already deletes every row above;
    this asserts redeem() recovers instead of raising."""
    balance = store.redeem("license-a", 1000)
    assert balance.omni_limit == 1000
    assert balance.omnis_consumed == 0


def test_redeem_tops_up_an_existing_balance(store):
    store.redeem("license-a", 1000)
    balance = store.redeem("license-b", 500)
    assert balance.omni_limit == 1500


def test_redeem_same_license_id_twice_raises_and_does_not_double_credit(store):
    store.redeem("license-a", 1000)
    with pytest.raises(LicenseAlreadyRedeemedError):
        store.redeem("license-a", 1000)
    assert store.get_balance().omni_limit == 1000  # not 2000


def test_get_balance_on_a_fresh_store_is_zero(store):
    balance = store.get_balance()
    assert balance.omni_limit == 0
    assert balance.omnis_consumed == 0
    assert balance.remaining == 0


def test_ensure_reserved_succeeds_within_allowance(store):
    store.redeem("license-a", 100)
    assert store.ensure_reserved("job-1", chunk_count=10, image_count=0, omnis=50) is True
    assert store.get_balance().omnis_consumed == 50


def test_ensure_reserved_fails_over_allowance_and_charges_nothing(store):
    store.redeem("license-a", 10)
    assert store.ensure_reserved("job-1", chunk_count=1, image_count=0, omnis=11) is False
    assert store.get_balance().omnis_consumed == 0


def test_ensure_reserved_exact_allowance_succeeds(store):
    store.redeem("license-a", 10)
    assert store.ensure_reserved("job-1", chunk_count=1, image_count=0, omnis=10) is True
    assert store.get_balance().remaining == 0


def test_ensure_reserved_is_idempotent_for_the_same_job(store):
    store.redeem("license-a", 100)
    assert store.ensure_reserved("job-1", chunk_count=1, image_count=0, omnis=30) is True
    # Same job_id again -- already charged, no-ops rather than double-charging.
    assert store.ensure_reserved("job-1", chunk_count=1, image_count=0, omnis=30) is True
    assert store.get_balance().omnis_consumed == 30


def test_ensure_reserved_with_no_balance_row_fails_cleanly(store):
    # No redeem() called -- omni_balance has no row at all.
    assert store.ensure_reserved("job-1", chunk_count=1, image_count=0, omnis=1) is False


def test_refund_returns_the_charge(store):
    store.redeem("license-a", 100)
    store.ensure_reserved("job-1", chunk_count=1, image_count=0, omnis=40)
    store.refund("job-1")
    assert store.get_balance().omnis_consumed == 0


def test_refund_of_an_uncharged_job_is_a_no_op(store):
    store.redeem("license-a", 100)
    store.refund("never-charged-job")
    assert store.get_balance().omnis_consumed == 0


def test_get_usage_by_jobs_returns_only_requested_jobs(store):
    store.redeem("license-a", 100)
    store.ensure_reserved("job-1", chunk_count=5, image_count=1, omnis=7)
    store.ensure_reserved("job-2", chunk_count=2, image_count=0, omnis=2)

    records = store.get_usage_by_jobs(["job-1"])
    assert len(records) == 1
    assert records[0].job_id == "job-1"
    assert records[0].chunk_count == 5
    assert records[0].image_count == 1
    assert records[0].omnis_charged == 7


def test_get_usage_by_jobs_with_empty_list_returns_empty(store):
    assert store.get_usage_by_jobs([]) == []
