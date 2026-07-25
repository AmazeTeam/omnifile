"""FastAPI DI accessors for apps/api_cloud -- mirrors apps/api/dependencies.py's
pattern: read singletons built at startup back out of app.state.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import HTTPException, Request

if TYPE_CHECKING:
    from omnifile.apps.api_cloud.store import CloudUser, CloudUserStore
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
