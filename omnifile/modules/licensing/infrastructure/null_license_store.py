"""No-op LicenseStore: every reservation succeeds, nothing is tracked.

Purpose:
    An explicit "Omni metering is disabled" adapter, for callers that build
    the indexing pipeline for something other than real user indexing --
    BEIR/corpus-eval benchmarking (modules/benchmark), or pipeline-behavior
    tests that aren't exercising licensing at all. Injected explicitly, the
    same way modules/benchmark/service.py injects ``_NoVlmClient`` instead
    of relying on a real ``OpenAICompatibleVisionClient`` default: passing
    ``license_store=None`` to ``build_text_indexing_engine`` means "use the
    real default" (a Postgres-backed, actually-metered store), same as it
    does for metadata_db/chunk_store/vector_store -- there is no other way
    to say "disable metering" than injecting this.
"""
from __future__ import annotations

from omnifile.modules.licensing.contracts.license_store import (
    LicenseStore,
    OmniBalance,
    OmniUsageRecord,
)


class NullLicenseStore(LicenseStore):
    def get_balance(self) -> OmniBalance:
        return OmniBalance(omni_limit=0, omnis_consumed=0)

    def redeem(self, license_id: str, omni_amount: int) -> OmniBalance:
        return self.get_balance()

    def ensure_reserved(
        self, job_id: str, chunk_count: int, image_count: int, omnis: int
    ) -> bool:
        return True

    def refund(self, job_id: str) -> None:
        return None

    def get_usage_by_jobs(self, job_ids: list[str]) -> list[OmniUsageRecord]:
        return []
