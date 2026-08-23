"""Admin plane: a thin, role-gated front end over the provider's user-management API.

Every handler here is behind `require_admin`, which is enforced server-side on each
request. Hiding the navigation entry for non-admins is presentation and is not the
control; the guard is.

The list and every mutation read and write through Keycloak. Nothing about a user is
stored locally.
"""
from __future__ import annotations

from typing import Annotated, Any

from litestar import Controller, Request, delete, get, post
from litestar.enums import RequestEncodingType
from litestar.params import Body
from litestar.response import Template

from app import sessions
from app.auth import require_admin
from app.kcadmin import AdminApiError, KeycloakAdmin

PAGE_SIZE = 10


def _kc(request: Request) -> KeycloakAdmin:
    return request.app.state.kcadmin


def _ctx(request: Request, **extra: Any) -> dict[str, Any]:
    from app.auth import current_session
    s = current_session(request) or {}
    return {"username": s.get("username", ""), "is_admin": True, **extra}


def _table(request: Request, query: str = "", page: int = 0) -> Template:
    """Render the table fragment.

    A plain function, not a call to the route handler: Litestar turns a decorated
    controller method into a route-handler object, so `self.users_table(...)` is not an
    ordinary method call and raises at runtime.
    """
    kc = _kc(request)
    role = request.app.state.settings.admin_role
    return Template("_users_table.html.j2", context=_ctx(request, **_rows(kc, role, query, page)))


def _rows(kc: KeycloakAdmin, admin_role: str, query: str, page: int) -> dict[str, Any]:
    first = page * PAGE_SIZE
    users = kc.list_users(first=first, max_results=PAGE_SIZE, search=query or None)
    total = kc.count_users(search=query or None)
    for u in users:
        u["is_admin"] = admin_role in kc.user_realm_roles(u["id"])
    return {"users": users, "query": query, "page": page,
            "has_next": first + len(users) < total, "total": total}


class AdminController(Controller):
    path = "/admin"
    guards = [require_admin]

    @get("/users", sync_to_thread=True)
    def users(self, request: Request, q: str = "", page: int = 0) -> Template:
        kc = _kc(request)
        role = request.app.state.settings.admin_role
        return Template("admin_users.html.j2",
                        context=_ctx(request, **_rows(kc, role, q, page)))

    @get("/users/table", sync_to_thread=True)
    def users_table(self, request: Request, q: str = "", page: int = 0) -> Template:
        """htmx target: the table alone, so search and paging swap without a reload."""
        return _table(request, query=q, page=page)

    @post("/users", sync_to_thread=True)
    def create(self, request: Request,
               data: Annotated[dict[str, str], Body(media_type=RequestEncodingType.URL_ENCODED)]
               ) -> Template:
        kc = _kc(request)
        kc.create_user(username=data["username"].strip(), email=data.get("email", "").strip(),
                       first_name=data.get("first_name", "").strip(),
                       last_name=data.get("last_name", "").strip(),
                       password=data.get("password") or None)
        return _table(request)

    @post("/users/{user_id:str}/edit", sync_to_thread=True)
    def edit(self, request: Request, user_id: str,
             data: Annotated[dict[str, str], Body(media_type=RequestEncodingType.URL_ENCODED)]
             ) -> Template:
        """Sends only the fields present. The provider merges, so omitted fields survive."""
        changes = {k: v for k, v in (
            ("firstName", data.get("first_name")),
            ("lastName", data.get("last_name")),
            ("email", data.get("email")),
        ) if v is not None}
        _kc(request).update_user(user_id, changes)
        return _table(request, query=data.get("q", ""), page=int(data.get("page", 0) or 0))

    # Note: the path parameter here must not be called `state` -- Litestar reserves that
    # kwarg name for application state and rejects the handler at startup.
    @post("/users/{user_id:str}/enable", sync_to_thread=True)
    def enable(self, request: Request, user_id: str) -> Template:
        _kc(request).set_enabled(user_id, True)
        return _table(request)

    @post("/users/{user_id:str}/disable", sync_to_thread=True)
    def disable(self, request: Request, user_id: str) -> Template:
        _kc(request).set_enabled(user_id, False)
        return _table(request)

    @post("/users/{user_id:str}/reset-password", sync_to_thread=True)
    def reset_password(self, request: Request, user_id: str,
                       data: Annotated[dict[str, str],
                                       Body(media_type=RequestEncodingType.URL_ENCODED)]
                       ) -> Template:
        _kc(request).reset_password(user_id, data.get("password") or "changeme123",
                                    temporary=True)
        return _table(request)

    @post("/users/{user_id:str}/role/{action:str}", sync_to_thread=True)
    def role(self, request: Request, user_id: str, action: str) -> Template:
        kc = _kc(request)
        role_name = request.app.state.settings.admin_role
        if action == "grant":
            kc.grant_realm_role(user_id, role_name)
        else:
            kc.revoke_realm_role(user_id, role_name)
        return _table(request)

    @post("/users/{user_id:str}/logout", sync_to_thread=True)
    async def force_logout(self, request: Request, user_id: str) -> Template:
        kc = _kc(request)
        kc.logout_user(user_id)
        # The provider's session is gone; drop ours too, or the user keeps browsing on a
        # local session whose refresh will merely fail later.
        await sessions.delete_sessions_for_subject(user_id)
        return _table(request)

    @post("/users/{user_id:str}/delete", sync_to_thread=True)
    async def remove(self, request: Request, user_id: str) -> Template:
        _kc(request).delete_user(user_id)
        await sessions.delete_sessions_for_subject(user_id)
        return _table(request)
