"""
Per-tenant service wiring (Milestone 2 -- ADR 0002).

Purpose:
    Build the exact same indexing/search/answer services desktop uses
    (build_text_indexing_engine / build_search_service / build_answer_service,
    all unchanged, all from modules/) against one tenant's own database, and
    cache them for the process lifetime -- rebuilding per request would
    reload the embedding model on every call, which is too slow to do more
    than once per tenant.

Tenant resolution:
    Callers pass a user id already resolved from the authenticated session
    (see dependencies.py's get_current_user) -- this module never accepts a
    client-supplied tenant id.

Depends on: tenant_db.py (database provisioning) + the shared-core factories.
Called by: omnifile/apps/api_cloud/dependencies.py.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from omnifile.apps.api_cloud.tenant_db import ensure_tenant_database
from omnifile.config.worker import WorkerConfig

if TYPE_CHECKING:
    from omnifile.modules.generation.application.answer_service import AnswerService
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.contracts.search_interface import ISearchService
    from omnifile.modules.text_indexing.contracts.engine import ITextIndexingEngine


@dataclass
class TenantServices:
    """One user's fully-wired services -- the shared-core objects desktop
    already uses, just pointed at that user's own database."""

    worker_config: WorkerConfig
    indexing_engine: "ITextIndexingEngine"
    search_service: "ISearchService"
    answer_service: "AnswerService"
    metadata_db: "MetadataDB"
    # Set by routes/index.py after each Drive download -- lets the next
    # /index call clean up the previous run's temp directory instead of
    # leaking one per call for the process's lifetime. None until the first
    # successful index.
    last_drive_temp_dir: Path | None = field(default=None)


class TenantServiceRegistry:
    """
    Responsibility:
        Build TenantServices for a user on first use, then return the same
        instance on every later call for that user (this process's lifetime
        only -- not persisted, not shared across processes).

    Expected lifecycle:
        One registry per cloud API process, built once at startup
        (app.state.tenant_registry) and read by every authenticated request.
    """

    def __init__(self, cloud_database_url: str) -> None:
        self._cloud_database_url = cloud_database_url
        self._lock = threading.Lock()
        self._by_user: dict[str, TenantServices] = {}

    def get(self, user_id: str) -> TenantServices:
        with self._lock:
            services = self._by_user.get(user_id)
            if services is None:
                services = self._build(user_id)
                self._by_user[user_id] = services
            return services

    def _build(self, user_id: str) -> TenantServices:
        from omnifile.modules.generation.application.factory import build_answer_service
        from omnifile.modules.metadata_storage.infrastructure.postgres import (
            PostgresMetadataDB,
        )
        from omnifile.modules.retrieval.application.factory import build_search_service
        from omnifile.modules.text_indexing.application.factory import (
            build_text_indexing_engine,
        )

        tenant_db_url = ensure_tenant_database(self._cloud_database_url, user_id)
        worker_config = WorkerConfig(metadata_database_url=tenant_db_url)

        # Built once, passed into both factories below -- same pattern
        # apps/api/main.py's lifespan uses, one metadata connection object
        # shared rather than each factory building its own.
        metadata_db = PostgresMetadataDB(tenant_db_url)

        search_service = build_search_service(worker_config)
        indexing_engine = build_text_indexing_engine(worker_config, metadata_db=metadata_db)
        # Reuses the search_service just built rather than letting
        # build_answer_service construct its own -- one embedding model load,
        # not two, matching apps/api/main.py's existing lifespan pattern.
        answer_service = build_answer_service(
            worker_config, search_service=search_service, metadata_db=metadata_db
        )

        return TenantServices(
            worker_config=worker_config,
            indexing_engine=indexing_engine,
            search_service=search_service,
            answer_service=answer_service,
            metadata_db=metadata_db,
        )
