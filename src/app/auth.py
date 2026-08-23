"""The shared authentication layer.

Everything is protected by default. A handler opts out with `opt={"public": True}`;
adding a protected page therefore requires writing no auth code at all.

The layer carries four corrections, each of which a naive implementation gets wrong:

* it validates against a **pinned issuer** while reaching the provider over whatever
  network route this process actually has;
* it reads roles from `realm_access.roles`, which the realm seed puts in both tokens
  (Keycloak's default leaves them out of the ID token entirely);
* it **refreshes** an expired access token mid-request, so handlers never see one; and
* it answers an unauthenticated request **differently depending on who asked**. A browser
  navigation gets a 302. An htmx request gets 200 with `HX-Redirect`, because htmx cannot
  follow a cross-origin 302 -- the provider sends no CORS headers, so the fetch fails and
  the user's click does nothing at all. That silent dead click is the whole reason this
  distinction exists.
"""
from __future__ import annotations

from typing import Any

from litestar.connection import ASGIConnection
from litestar.exceptions import NotAuthorizedException, PermissionDeniedException
from litestar.handlers.base import BaseRouteHandler
from litestar.response import Redirect, Response
from litestar_htmx import ClientRedirect

from app import sessions
from app.oidc import OidcClient, OidcError, TokenInvalid

SESSION_KEY = "app_session"


def _is_public(route_handler: BaseRouteHandler) -> bool:
    return bool(route_handler.opt.get("public", False))


def _is_htmx(connection: ASGIConnection) -> bool:
    return connection.headers.get("hx-request", "").lower() == "true"


def login_url_for(connection: ASGIConnection) -> str:
    from urllib.parse import quote
    target = connection.scope.get("raw_path") or b""
    path = target.decode() if isinstance(target, bytes) else str(connection.url.path)
    return f"/auth/login?next={quote(path, safe='')}"


async def require_session(connection: ASGIConnection, route_handler: BaseRouteHandler) -> None:
    """Default-deny guard. Loads the session, refreshes the access token if it has
    expired, and puts the result where handlers can read it."""
    if _is_public(route_handler):
        return

    sid = connection.cookies.get(sessions.COOKIE_NAME)
    if not sid:
        raise NotAuthorizedException("no session")

    row = await sessions.read_session_row(sid)
    if row is None:
        raise NotAuthorizedException("session not found")

    if sessions.needs_refresh(row["access_expires_at"]):
        client: OidcClient = connection.app.state.oidc
        try:
            tokens = client.refresh(row["refresh_token"])
        except OidcError as exc:
            # The provider session is gone as well as the local one. Make them sign in.
            await sessions.delete_session(sid)
            raise NotAuthorizedException(f"session expired: {exc}") from exc
        await sessions.store_refreshed(sid, tokens)
        row = await sessions.read_session_row(sid)

    connection.scope.setdefault("state", {})
    connection.scope["state"][SESSION_KEY] = row


async def require_admin(connection: ASGIConnection, route_handler: BaseRouteHandler) -> None:
    """Role gate. Runs after require_session, so the session is already loaded.

    Authorisation is enforced here, on the server, for every admin request. Hiding the
    navigation entry is presentation and is not a substitute for this.
    """
    row = current_session(connection)
    if row is None:
        raise NotAuthorizedException("no session")
    admin_role = connection.app.state.settings.admin_role
    if admin_role not in row["roles"]:
        raise PermissionDeniedException("admin role required")


def current_session(connection: ASGIConnection) -> dict[str, Any] | None:
    return (connection.scope.get("state") or {}).get(SESSION_KEY)


def unauthorized_handler(request: Any, exc: NotAuthorizedException) -> Response:
    """The one place the htmx / browser distinction is made."""
    target = login_url_for(request)
    if _is_htmx(request):
        # 200 + HX-Redirect, and no Location: htmx performs a top-level navigation.
        # A 302 here would be followed by the XHR, blocked by the absence of CORS
        # headers on the provider, and swallowed -- the dead click.
        return ClientRedirect(target)
    return Redirect(target, status_code=302)


def forbidden_handler(request: Any, exc: PermissionDeniedException) -> Response:
    from litestar import MediaType
    return Response(
        content="Forbidden", status_code=403, media_type=MediaType.TEXT,
    )
