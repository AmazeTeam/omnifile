"""FastAPI DI accessors for apps/api_cloud -- mirrors apps/api/dependencies.py's
pattern: read singletons built at startup back out of app.state.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import Depends, HTTPException, Request

if TYPE_CHECKING:
    from omnifile.apps.api_cloud.drive_store import DriveStore
    from omnifile.apps.api_cloud.store import CloudUser, CloudUserStore
    from omnifile.apps.api_cloud.tenant_services import TenantServiceRegistry, TenantServices
    from omnifile.config.cloud import CloudConfig


def get_config(request: Request) -> "CloudConfig":
    return request.app.state.config


def get_store(request: Request) -> "CloudUserStore":
    return request.app.state.store


def get_current_user(request: Request) -> "CloudUser":
    """Raises 401 if the session cookie is missing, unknown, or expired."""
    config: "CloudConfig" = request.app.state.config
    store: "CloudUserStore" = request.app.state.store

    token = request.cookies.get(config.session_cookie_name)
    user = store.get_user_by_session_token(token) if token else None
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated.")
    return user


def get_tenant_services(
    request: Request, user: "CloudUser" = Depends(get_current_user)
) -> "TenantServices":
    """The signed-in user's own indexing/search/answer services, tenant-scoped
    to their own database. ``user`` comes only from the authenticated
    session (get_current_user) -- never from a client-supplied id."""
    registry: "TenantServiceRegistry" = request.app.state.tenant_registry
    return registry.get(user.id)


def get_drive_store(request: Request) -> "DriveStore":
    return request.app.state.drive_store
