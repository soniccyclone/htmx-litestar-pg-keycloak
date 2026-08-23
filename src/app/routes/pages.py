"""The application's own pages. Protected by default -- neither carries auth code."""
from __future__ import annotations

from litestar import Request, get
from litestar.response import Template

from app.auth import current_session


@get("/", sync_to_thread=False)
def index(request: Request) -> Template:
    row = current_session(request)
    return Template("hello.html.j2", context={
        "display_name": row["display_name"] or row["username"],
        "username": row["username"],
        "is_admin": request.app.state.settings.admin_role in row["roles"],
    })


@get("/dashboard", sync_to_thread=False)
def dashboard(request: Request) -> Template:
    row = current_session(request)
    return Template("hello.html.j2", context={
        "display_name": row["display_name"] or row["username"],
        "username": row["username"],
        "is_admin": request.app.state.settings.admin_role in row["roles"],
    })


@get("/fragments/greeting", sync_to_thread=False)
def greeting_fragment(request: Request) -> Template:
    """An htmx-driven fragment. Exists so the expired-token path has something to click:
    it is the request that silently dies when the layer answers with a bare 302."""
    row = current_session(request)
    return Template("_greeting.html.j2", context={
        "display_name": row["display_name"] or row["username"],
    })


@get("/healthz", opt={"public": True}, sync_to_thread=False)
def healthz() -> dict[str, str]:
    """Liveness only: says this process is serving, not that the system is well."""
    return {"status": "ok"}
