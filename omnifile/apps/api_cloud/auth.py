"""Google sign-in: login redirect, OAuth callback, /me, logout.

Two distinct "session" concepts, easy to conflate:
  - Authlib/Starlette's SessionMiddleware cookie: short-lived, signed, holds
    only the OAuth CSRF `state` during the login redirect round-trip.
    Required by Authlib's starlette integration; application code never
    reads it directly.
  - This app's own session cookie (set in the callback below): an opaque,
    server-issued token backing a `sessions` row in CloudUserStore. This is
    what /me and every future authenticated route actually check.

Scope requested: `openid email profile` plus `drive.readonly` (Milestone 3)
-- bundled into the same consent screen rather than a separate incremental-
auth step, to avoid a second OAuth round trip. Known trade-off: Google's
`prompt=consent` (needed to guarantee a refresh_token every time -- see
below) means the consent screen shows on every login, not just the first --
accepted for MVP simplicity, see HANDOFF.md.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.responses import RedirectResponse

from omnifile.apps.api_cloud.dependencies import get_config, get_current_user, get_drive_store, get_store

if TYPE_CHECKING:
    from omnifile.apps.api_cloud.drive_store import DriveStore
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
        client_kwargs={"scope": "openid email profile https://www.googleapis.com/auth/drive.readonly"},
    )
    return oauth


@router.get("/auth/google/login")
async def login(request: Request, config: "CloudConfig" = Depends(get_config)):
    oauth = request.app.state.oauth
    response = await oauth.google.authorize_redirect(
        request,
        config.google_redirect_uri,
        # access_type=offline + prompt=consent: without both, Google only
        # returns a refresh_token on a user's very first-ever consent grant
        # -- every later login would silently omit it, and Drive access
        # would only work until the short-lived access token expired.
        access_type="offline",
        prompt="consent",
    )
    # TEMPORARY diagnostic logging -- remove once MismatchingStateError is
    # resolved. request.session is the decoded Starlette "session" cookie
    # (default name "session", NOT omnifile_cloud_session -- that one is our
    # own app-session cookie, set later and irrelevant to this check).
    state_keys = [k for k in request.session.keys() if k.startswith("_state_")]
    logger.warning(
        "DIAG /login host=%s session_keys=%r has_state_key=%s",
        request.url.hostname,
        list(request.session.keys()),
        bool(state_keys),
    )
    return response


@router.get("/auth/google/callback")
async def callback(
    request: Request,
    config: "CloudConfig" = Depends(get_config),
    store: "CloudUserStore" = Depends(get_store),
    drive_store: "DriveStore" = Depends(get_drive_store),
):
    oauth = request.app.state.oauth
    # TEMPORARY diagnostic logging -- remove once MismatchingStateError is
    # resolved. Same request.session check as /login, done BEFORE
    # authorize_access_token() so it's captured even if that call raises.
    state_keys = [k for k in request.session.keys() if k.startswith("_state_")]
    logger.warning(
        "DIAG /callback host=%s session_keys=%r has_state_key=%s cookie_header_present=%s",
        request.url.hostname,
        list(request.session.keys()),
        bool(state_keys),
        "cookie" in request.headers,
    )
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

    # Only present when Google actually issues one (see prompt=consent above
    # for why that should be every login) -- if absent for some edge-case
    # reason, don't overwrite a previously-stored valid token with nothing.
    refresh_token = token.get("refresh_token")
    if refresh_token:
        drive_store.save_refresh_token(user.id, refresh_token)

    # Redirects to the minimal web UI (web.py) -- the whole point of this
    # session cookie existing is for a browser to use it next.
    response = RedirectResponse(url="/")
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
