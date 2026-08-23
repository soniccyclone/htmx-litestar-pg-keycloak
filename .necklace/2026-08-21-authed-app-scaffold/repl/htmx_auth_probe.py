"""Probe: does one shared auth layer really answer htmx and browser differently?
Proves the mechanism the spec's 'shared authentication layer' depends on."""
from litestar import Litestar, get
from litestar.connection import ASGIConnection
from litestar.response import Redirect
from litestar.testing import create_test_client
from litestar_htmx import ClientRedirect, HTMXRequest, HTMXPlugin
from litestar.exceptions import NotAuthorizedException
from litestar.types import ASGIApp, Receive, Scope, Send

LOGIN = "/auth/login?next=%2Fdashboard"

def auth_middleware(app: ASGIApp) -> ASGIApp:
    """The shared layer: unauthenticated response varies on who asked."""
    async def middleware(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
            authed = "session" in headers.get("cookie", "")
            if not authed and scope["path"].startswith("/dashboard"):
                is_htmx = headers.get("hx-request") == "true"
                resp = ClientRedirect(LOGIN) if is_htmx else Redirect(LOGIN, status_code=302)
                await resp.to_asgi_response(app=None, request=HTMXRequest(scope, receive, send))(scope, receive, send)
                return
        await app(scope, receive, send)
    return middleware

@get("/dashboard")
async def dashboard() -> str:
    return "<p>hello</p>"

app = Litestar([dashboard], plugins=[HTMXPlugin()], middleware=[auth_middleware])

with create_test_client(route_handlers=[dashboard], plugins=[HTMXPlugin()],
                        middleware=[auth_middleware], request_class=HTMXRequest) as c:
    print("=== browser navigation, no session ===")
    r = c.get("/dashboard", follow_redirects=False)
    print(f"   status={r.status_code}  Location={r.headers.get('location')!r}  HX-Redirect={r.headers.get('hx-redirect')!r}")

    print("=== htmx request, no session (THE case that silently dies) ===")
    r = c.get("/dashboard", headers={"HX-Request": "true"}, follow_redirects=False)
    print(f"   status={r.status_code}  Location={r.headers.get('location')!r}  HX-Redirect={r.headers.get('hx-redirect')!r}")

    print("=== authenticated ===")
    c.cookies.set("session", "abc")
    r = c.get("/dashboard", headers={"HX-Request": "true"}, follow_redirects=False)
    print(f"   status={r.status_code}  body={r.text!r}")
