"""FastAPI entry point for the cloud web app -- run with
`uvicorn omnifile.apps.api_cloud.main:app --reload --port 8001`.

A separate process/app from omnifile/apps/api (the desktop-facing backend):
different port, different database (CLOUD_DATABASE_URL, not
METADATA_DATABASE_URL), different dependency extra (`cloud`, not installed
by a desktop-only `pip install -e .`). Desktop never imports anything from
this package, and this package never imports desktop-only code.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from starlette.middleware.sessions import SessionMiddleware

from omnifile.apps.api_cloud.auth import build_oauth_client
from omnifile.apps.api_cloud.auth import router as auth_router
from omnifile.config.cloud import CloudConfig
from omnifile.config.env import load_local_env

logger = logging.getLogger(__name__)


def create_app(config: "CloudConfig | None" = None) -> FastAPI:
    """Build the cloud FastAPI app. ``config`` is injectable so tests can run
    against dummy Google credentials and a test database without touching
    process env.

    ``load_local_env()`` runs here, before ``CloudConfig()`` is constructed
    below when no config is passed in -- not inside ``lifespan``. CloudConfig's
    fields read os.environ at construction time (dataclass default_factory),
    which for the module-level `app = create_app()` below happens at import
    time; loading .env only in lifespan (which fires later, at ASGI startup)
    left every field reading an empty environment, silently defaulting to
    None. (Caught live: this was sending `client_id=None` to Google on every
    request.)
    """
    load_local_env()
    config = config or CloudConfig()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        from omnifile.apps.api_cloud.store import CloudUserStore
        from omnifile.apps.api_cloud.tenant_services import TenantServiceRegistry

        app.state.store = CloudUserStore(config.cloud_database_url)
        # No DB access here -- tenant databases are provisioned lazily, on
        # first request for that user (see TenantServiceRegistry.get()).
        app.state.tenant_registry = TenantServiceRegistry(config.cloud_database_url)
        logger.info("apps/api_cloud ready: users/sessions store wired.")
        yield

    app = FastAPI(title="OmniFile Cloud API", lifespan=lifespan)
    app.state.config = config
    app.state.oauth = build_oauth_client(config)

    # Only for Authlib's login-flow CSRF state (short-lived, framework-
    # required) -- NOT the app's own session cookie, which is a separate
    # opaque, DB-backed token issued in auth.py.
    app.add_middleware(SessionMiddleware, secret_key=config.oauth_state_secret)

    app.include_router(auth_router)

    @app.get("/health")
    def health() -> dict[str, bool]:
        return {"reachable": True}

    return app


app = create_app()
