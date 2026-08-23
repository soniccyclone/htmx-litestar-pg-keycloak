"""Sign-in, callback, sign-out. The only routes that are public by design."""
from __future__ import annotations

import secrets
from urllib.parse import unquote

from litestar import Request, Response, get
from litestar.response import Redirect

from app import sessions
from app.auth import current_session
from app.oidc import OidcClient, OidcError, TokenInvalid

STATE_COOKIE = "app_oauth_state"
NEXT_COOKIE = "app_oauth_next"


@get("/auth/login", opt={"public": True}, sync_to_thread=False)
def login(request: Request) -> Response:
    """Send the browser to the provider, remembering where it was going.

    The state value is minted here and checked in the callback; a callback whose state
    does not match is refused, which is what stops a forged callback establishing a
    session.
    """
    client: OidcClient = request.app.state.oidc
    state = secrets.token_urlsafe(24)
    nxt = request.query_params.get("next", "/")
    response = Redirect(client.authorization_url(state=state), status_code=302)
    response.set_cookie(STATE_COOKIE, state, httponly=True, samesite="lax", max_age=600)
    response.set_cookie(NEXT_COOKIE, nxt, httponly=True, samesite="lax", max_age=600)
    return response


@get("/auth/callback", opt={"public": True})
async def callback(request: Request) -> Response:
    client: OidcClient = request.app.state.oidc

    expected = request.cookies.get(STATE_COOKIE)
    supplied = request.query_params.get("state")
    if not expected or not supplied or not secrets.compare_digest(expected, supplied):
        return Response(content="Invalid state", status_code=400, media_type="text/plain")

    code = request.query_params.get("code")
    if not code:
        return Response(content="Missing code", status_code=400, media_type="text/plain")

    try:
        tokens = client.exchange_code(code)
    except OidcError as exc:
        # A replayed code lands here: the provider refuses the second exchange.
        return Response(content=f"Code exchange refused: {exc}", status_code=400,
                        media_type="text/plain")

    try:
        claims = client.validate(tokens["access_token"])
    except TokenInvalid as exc:
        return Response(content=f"Token rejected: {exc}", status_code=400, media_type="text/plain")

    sid = await sessions.create_session(tokens=tokens, claims=claims)
    target = unquote(request.cookies.get(NEXT_COOKIE) or "/") or "/"
    if not target.startswith("/"):
        target = "/"  # never redirect off-site on the strength of a cookie

    response = Redirect(target, status_code=302)
    response.set_cookie(sessions.COOKIE_NAME, sid, httponly=True, samesite="lax", path="/")
    response.delete_cookie(STATE_COOKIE)
    response.delete_cookie(NEXT_COOKIE)
    return response


@get("/auth/logout", opt={"public": True})
async def logout(request: Request) -> Response:
    """End the local session *and* the provider's, so the next sign-in is a real one."""
    sid = request.cookies.get(sessions.COOKIE_NAME)
    target = "/"
    if sid:
        row = await sessions.read_session_row(sid)
        await sessions.delete_session(sid)
        if row:
            client: OidcClient = request.app.state.oidc
            client.end_provider_session(row["refresh_token"])
            target = client.logout_url(id_token=row["id_token"],
                                       post_logout=request.app.state.settings.base_url + "/")
    response = Redirect(target, status_code=302)
    response.delete_cookie(sessions.COOKIE_NAME, path="/")
    return response
