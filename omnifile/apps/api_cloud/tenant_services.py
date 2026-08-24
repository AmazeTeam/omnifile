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
from omnifile.apps.api_shared.wire import Provider
from omnifile.config.generation import GenerationConfig
from omnifile.config.omni import OmniPricingConfig
from omnifile.config.retrieval import RetrievalConfig
from omnifile.config.worker import WorkerConfig

if TYPE_CHECKING:
    from omnifile.modules.agentic.contracts.chat_agent import IChatAgent
    from omnifile.modules.conversation.contracts.chat_store import ChatStore
    from omnifile.modules.generation.application.answer_service import AnswerService
    from omnifile.modules.licensing.contracts.license_store import LicenseStore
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
    # /ask goes through this now (search-as-a-tool, see
    # docs/agentic/chat_agent_plan.md) -- built with no organization tool:
    # cloud has no local filesystem to organize, same reason
    # apps/api_cloud/routes/organize.py stays analysis-only. answer_service
    # above stays built and wired the same as desktop's app.state.
    chat_agent: "IChatAgent"
    metadata_db: "MetadataDB"
    chat_store: "ChatStore"
    license_store: "LicenseStore"
    # Set by routes/index.py after each Drive download -- lets the next
    # /index call clean up the previous run's temp directory instead of
    # leaking one per call for the process's lifetime. None until the first
    # successful index.
    last_drive_temp_dir: Path | None = field(default=None)
    # Per-tenant equivalent of desktop's app.state.{generation_config,
    # retrieval_config,provider} (apps/api/main.py) -- one LLM/retrieval
    # config per user instead of one per process. Same defaults desktop
    # starts with (GenerationConfig() -> Groq). Mutated in place by
    # routes/settings.py's POST /settings, same reasoning as desktop's
    # _rebuild_answer_service: a dataclass field reassignment is effectively
    # atomic under the GIL, so an in-flight request finishes against the old
    # value and anything after the update sees the new one.
    generation_config: GenerationConfig = field(default_factory=GenerationConfig)
    retrieval_config: RetrievalConfig = field(default_factory=RetrievalConfig)
    provider: Provider = field(default="groq")
    # Process-wide Omni pricing rule (task §11) -- not really per-tenant, but
    # kept alongside the other configs here so licensing routes read it the
    # same way (Depends(get_tenant_services)) as everything else, rather than
    # introducing a second dependency path just for this one value.
    omni_pricing: OmniPricingConfig = field(default_factory=OmniPricingConfig)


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
        from omnifile.modules.agentic.application.factory import DISABLED, build_chat_agent
        from omnifile.modules.conversation.infrastructure.postgres_chat_store import (
            PostgresChatStore,
        )
        from omnifile.modules.embedding.infrastructure.local_embedding import (
            LocalEmbeddingService,
        )
        from omnifile.modules.generation.application.factory import build_answer_service
        from omnifile.modules.licensing.infrastructure.postgres_license_store import (
            PostgresLicenseStore,
        )
        from omnifile.modules.metadata_storage.infrastructure.postgres import (
            PostgresMetadataDB,
        )
        from omnifile.modules.retrieval.application.factory import build_search_service
        from omnifile.modules.storage.infrastructure.vectore_store_repo import PgVectorStore
        from omnifile.modules.text_indexing.application.factory import (
            build_text_indexing_engine,
        )

        tenant_db_url = ensure_tenant_database(self._cloud_database_url, user_id)
        worker_config = WorkerConfig(metadata_database_url=tenant_db_url)

        # Built once each and passed into the factories below -- these are
        # the exact instances stored on the returned TenantServices, so a
        # later POST /settings mutating retrieval_config.default_top_k (or
        # rebuilding answer_service from a new generation_config) affects
        # the live search_service/answer_service already in use, same
        # "mutate the object search reads live from" pattern apps/api/main.py
        # uses for its process-wide config.
        retrieval_config = RetrievalConfig()
        generation_config = GenerationConfig()

        # Built once, passed into both factories below -- same pattern
        # apps/api/main.py's lifespan uses, one metadata connection object
        # shared rather than each factory building its own.
        metadata_db = PostgresMetadataDB(tenant_db_url)
        # Same tenant database, no separate user_id column needed -- the
        # database itself is this tenant's isolation boundary, same as
        # metadata_db above.
        chat_store = PostgresChatStore(tenant_db_url)
        license_store = PostgresLicenseStore(tenant_db_url)
        omni_pricing = OmniPricingConfig()

        # Built once and shared with both factories below, same reason
        # apps/api/main.py's lifespan shares its own: LocalEmbeddingService
        # loads its weights on a background thread and blocks inside
        # .embed() until ready (see local_embedding.py) -- passing one
        # shared instance into both means this tenant's first search/index
        # call pays that wait once, not twice from two independently-loaded
        # models. Unlike apps/api/main.py's lifespan, there's no fast path
        # here to resolve the vector dimension without the model (no schema
        # check against an existing vectors table for this tenant), so this
        # always needs the model loaded right away -- this whole _build()
        # already only runs lazily, on a tenant's first request, not at
        # process startup, so there is no "app launch" moment to protect it
        # from here the way there is on desktop.
        embedder = LocalEmbeddingService(worker_config.embedding_model_name)
        vector_store = PgVectorStore(
            dimension=len(embedder.embed([{"chunk_id": 0, "text": "probe"}], "probe")[0].vector),
            database_url=tenant_db_url,
            embedding_model=worker_config.embedding_model_name,
        )

        search_service = build_search_service(
            worker_config, retrieval_config, embedder=embedder, vector_store=vector_store,
            metadata_db=metadata_db,
        )
        indexing_engine = build_text_indexing_engine(
            worker_config, metadata_db=metadata_db, embedder=embedder, vector_store=vector_store,
            license_store=license_store, omni_pricing=omni_pricing,
        )
        # Reuses the search_service just built rather than letting
        # build_answer_service construct its own -- one embedding model load,
        # not two, matching apps/api/main.py's existing lifespan pattern.
        answer_service = build_answer_service(
            worker_config,
            generation_config,
            search_service=search_service,
            metadata_db=metadata_db,
            chat_store=chat_store,
        )
        # organization_agent_factory=DISABLED: no propose_organization tool on
        # cloud -- there is no tenant filesystem to analyze or move files in
        # (see apps/api_cloud/routes/organize.py, which stays analysis-only
        # for the same reason). search stays available as a tool either way.
        chat_agent = build_chat_agent(
            worker_config,
            generation_config,
            search_service=search_service,
            metadata_db=metadata_db,
            chat_store=chat_store,
            organization_agent_factory=DISABLED,
            plan_registry=DISABLED,
        )

        return TenantServices(
            worker_config=worker_config,
            indexing_engine=indexing_engine,
            search_service=search_service,
            answer_service=answer_service,
            chat_agent=chat_agent,
            metadata_db=metadata_db,
            chat_store=chat_store,
            license_store=license_store,
            generation_config=generation_config,
            retrieval_config=retrieval_config,
            omni_pricing=omni_pricing,
        )
