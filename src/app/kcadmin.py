"""Client for the provider's user-management API.

The admin plane is a thin front end over this. There is no local user table: Keycloak is
the system of record, and a mirror would buy nothing while costing a two-writer problem.

Authenticates as the application client's own **service account**, which holds a scoped
grant -- user management and realm read, not realm administration. Verified by negative
control: this account cannot create clients.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import Settings


class AdminApiError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(f"provider refused the request ({status}): {detail}")
        self.status = status
        self.detail = detail


@dataclass
class _CachedToken:
    value: str
    expires_at: float


class KeycloakAdmin:
    def __init__(self, *, internal_base: str, client_id: str, client_secret: str) -> None:
        self.base = internal_base.rstrip("/")
        self.client_id = client_id
        self.client_secret = client_secret
        self._token: _CachedToken | None = None
        # /realms/<name> -> /admin/realms/<name>
        head, _, realm = self.base.rpartition("/realms/")
        self.admin_base = f"{head}/admin/realms/{realm}"

    @classmethod
    def from_settings(cls, settings: Settings) -> "KeycloakAdmin":
        return cls(internal_base=settings.oidc_internal_base,
                   client_id=settings.oidc_client_id,
                   client_secret=settings.oidc_client_secret)

    def _access_token(self) -> str:
        now = time.monotonic()
        if self._token and self._token.expires_at > now + 10:
            return self._token.value
        r = httpx.post(f"{self.base}/protocol/openid-connect/token", data={
            "grant_type": "client_credentials",
            "client_id": self.client_id, "client_secret": self.client_secret,
        }, timeout=15.0)
        if r.status_code != 200:
            raise AdminApiError(r.status_code, "service account could not obtain a token")
        d = r.json()
        self._token = _CachedToken(d["access_token"], now + int(d.get("expires_in", 60)))
        return self._token.value

    def _request(self, method: str, path: str, **kw: Any) -> httpx.Response:
        r = httpx.request(method, f"{self.admin_base}{path}",
                          headers={"Authorization": f"Bearer {self._access_token()}"},
                          timeout=20.0, **kw)
        if r.status_code >= 400:
            raise AdminApiError(r.status_code, r.text[:300])
        return r

    # -- reads -----------------------------------------------------------------

    def list_users(self, *, first: int = 0, max_results: int = 10,
                   search: str | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"first": first, "max": max_results}
        if search:
            params["search"] = search
        return self._request("GET", "/users", params=params).json()

    def count_users(self, *, search: str | None = None) -> int:
        params = {"search": search} if search else {}
        return int(self._request("GET", "/users/count", params=params).json())

    def get_user(self, user_id: str) -> dict[str, Any]:
        return self._request("GET", f"/users/{user_id}").json()

    def realm_role(self, name: str) -> dict[str, Any]:
        return self._request("GET", f"/roles/{name}").json()

    def user_realm_roles(self, user_id: str) -> set[str]:
        d = self._request("GET", f"/users/{user_id}/role-mappings").json()
        return {r["name"] for r in d.get("realmMappings", [])}

    def sessions(self, user_id: str) -> list[dict[str, Any]]:
        return self._request("GET", f"/users/{user_id}/sessions").json()

    # -- writes ----------------------------------------------------------------

    def create_user(self, *, username: str, email: str = "", first_name: str = "",
                    last_name: str = "", password: str | None = None) -> str:
        body: dict[str, Any] = {
            "username": username, "enabled": True, "emailVerified": True,
            "email": email, "firstName": first_name, "lastName": last_name,
        }
        if password:
            body["credentials"] = [{"type": "password", "value": password, "temporary": False}]
        self._request("POST", "/users", json=body)
        found = self.list_users(search=username, max_results=50)
        for u in found:
            if u["username"] == username:
                return u["id"]
        raise AdminApiError(500, f"created {username} but could not find it afterwards")

    def update_user(self, user_id: str, changes: dict[str, Any]) -> None:
        """Partial bodies are a genuine merge: fields left out are preserved. Verified
        directly, so the edit form sends only what changed and needs no read-modify-write."""
        self._request("PUT", f"/users/{user_id}", json=changes)

    def set_enabled(self, user_id: str, enabled: bool) -> None:
        self.update_user(user_id, {"enabled": enabled})

    def reset_password(self, user_id: str, password: str, *, temporary: bool = True) -> None:
        self._request("PUT", f"/users/{user_id}/reset-password",
                      json={"type": "password", "value": password, "temporary": temporary})

    def grant_realm_role(self, user_id: str, role_name: str) -> None:
        self._request("POST", f"/users/{user_id}/role-mappings/realm",
                      json=[self.realm_role(role_name)])

    def revoke_realm_role(self, user_id: str, role_name: str) -> None:
        self._request("DELETE", f"/users/{user_id}/role-mappings/realm",
                      json=[self.realm_role(role_name)])

    def logout_user(self, user_id: str) -> None:
        self._request("POST", f"/users/{user_id}/logout")

    def delete_user(self, user_id: str) -> None:
        self._request("DELETE", f"/users/{user_id}")
