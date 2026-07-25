"""Google sign-in: login redirect, OAuth callback, /me, logout.

Two distinct "session" concepts, easy to conflate:
  - Authlib/Starlette's SessionMiddleware cookie: short-lived, signed, holds
    only the OAuth CSRF `state` during the login redirect round-trip.
    Required by Authlib's starlette integration; application code never
    reads it directly.
  - This app's own session cookie (set in the callback below): an opaque,
    server-issued token backing a `sessions` row in CloudUserStore. This is
    what /me and every future authenticated route actually check.

Scope requested is `openid email profile` only -- no Drive scope yet; that
is a later, separate milestone so this one's consent screen and review
surface stays minimal.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.responses import RedirectResponse

from omnifile.apps.api_cloud.dependencies import get_config, get_current_user, get_store

if TYPE_CHECKING:
    from omnifile.apps.api_cloud.store import CloudUser, CloudUserStore
    from omnifile.config.cloud import CloudConfig

logger = logging.getLogger(__name__)

router = APIRouter()


def build_oauth_client(config: "CloudConfig"):
    """One Authlib client per app instance (not a module-level global) so
    tests can spin up isolated apps with dummy credentials. Explicit
    authorize/token/userinfo URLs (not `server_metadata_url` discovery) so
    building the login redirect never makes a network call.
    """
    from authlib.integrations.starlette_client import OAuth

    oauth = OAuth()
    oauth.register(
        name="google",
        client_id=config.google_client_id,
        client_secret=config.google_client_secret,
        authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
        access_token_url="https://oauth2.googleapis.com/token",
        userinfo_endpoint="https://openidconnect.googleapis.com/v1/userinfo",
        # Required once the `openid` scope is requested -- Authlib validates
        # the returned ID token's signature against this JWKS. Google's JWKS
        # endpoint is stable/well-known, so this is supplied explicitly
        # rather than switching to `server_metadata_url` discovery (which
        # would add a live network call to every login, including in tests).
        jwks_uri="https://www.googleapis.com/oauth2/v3/certs",
        client_kwargs={"scope": "openid email profile"},
    )
    return oauth


@router.get("/auth/google/login")
async def login(request: Request, config: "CloudConfig" = Depends(get_config)):
    oauth = request.app.state.oauth
    return await oauth.google.authorize_redirect(request, config.google_redirect_uri)


@router.get("/auth/google/callback")
async def callback(
    request: Request,
    config: "CloudConfig" = Depends(get_config),
    store: "CloudUserStore" = Depends(get_store),
):
    oauth = request.app.state.oauth
    try:
        token = await oauth.google.authorize_access_token(request)
    except Exception:
        logger.exception("Google OAuth callback failed.")
        raise HTTPException(status_code=400, detail="Google sign-in failed.")

    userinfo = token.get("userinfo") or await oauth.google.userinfo(token=token)
    user = store.upsert_user_by_google_sub(
        google_sub=userinfo["sub"],
        email=userinfo["email"],
        name=userinfo.get("name"),
        picture=userinfo.get("picture"),
    )
    session_token = store.create_session(user.id, config.session_ttl_seconds)

    # Redirects to /me rather than a cloud frontend URL -- no cloud UI exists
    # yet (out of this milestone's scope); this is what makes the flow
    # manually verifiable in a browser today.
    response = RedirectResponse(url="/me")
    response.set_cookie(
        config.session_cookie_name,
        session_token,
        httponly=True,
        # Derived from the live request rather than a static True/config flag:
        # correct automatically in both plain-http local dev and https
        # production, with no env knob that could be left wrong in either.
        secure=request.url.scheme == "https",
        samesite="lax",
        max_age=config.session_ttl_seconds,
    )
    return response


@router.get("/me")
def me(user: "CloudUser" = Depends(get_current_user)) -> dict:
    return {"id": user.id, "email": user.email, "name": user.name, "picture": user.picture}


@router.post("/auth/logout")
def logout(
    response: Response,
    request: Request,
    config: "CloudConfig" = Depends(get_config),
    store: "CloudUserStore" = Depends(get_store),
) -> dict:
    token = request.cookies.get(config.session_cookie_name)
    if token:
        store.delete_session(token)
    response.delete_cookie(config.session_cookie_name)
    return {"loggedOut": True}
