"""OpenID Connect relying party.

Litestar ships no relying party -- its only OIDC-shaped code is OpenAPI metadata -- so
discovery, the code exchange, JWKS verification, refresh and logout all live here.

Two corrections are load-bearing, both found by measurement rather than documentation:

1. The **issuer is pinned**. Keycloak derives the issuer from the hostname it was reached
   by, so a token minted through the browser (`localhost:18080`) carries a different
   issuer from discovery fetched inside the container network (`keycloak:8080`). We
   validate `iss` against the configured browser-facing issuer while fetching endpoints
   over whatever route this process can actually reach.

2. The **audience is the client**, not `account`. Keycloak's default audience for an
   access token is `account`; the realm seed adds an audience mapper so our client
   appears, and this validator requires it.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from jwt import PyJWKClient

from app.config import Settings


class TokenInvalid(Exception):
    """A token failed validation: signature, issuer, audience, or expiry."""


class OidcError(Exception):
    """The provider could not be reached or refused a request."""


@dataclass(frozen=True, slots=True)
class Endpoints:
    authorization: str
    token: str
    userinfo: str
    jwks: str
    end_session: str


class OidcClient:
    def __init__(self, *, issuer: str, internal_base: str, client_id: str,
                 client_secret: str, callback_url: str) -> None:
        self.issuer = issuer.rstrip("/")
        self.internal_base = internal_base.rstrip("/")
        self.client_id = client_id
        self.client_secret = client_secret
        self.callback_url = callback_url
        self._endpoints: Endpoints | None = None
        self._jwks: PyJWKClient | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> "OidcClient":
        return cls(issuer=settings.oidc_issuer, internal_base=settings.oidc_internal_base,
                   client_id=settings.oidc_client_id, client_secret=settings.oidc_client_secret,
                   callback_url=settings.callback_url)

    # -- discovery -------------------------------------------------------------

    def discover(self) -> Endpoints:
        """Fetch discovery over the internal route. Endpoints come from the document;
        the issuer we trust comes from configuration, not from the document."""
        if self._endpoints is not None:
            return self._endpoints
        url = f"{self.internal_base}/.well-known/openid-configuration"
        try:
            doc = httpx.get(url, timeout=10.0).raise_for_status().json()
        except Exception as exc:  # noqa: BLE001 -- fail loudly, with the URL that failed
            raise OidcError(f"cannot reach the identity provider at {url}: {exc}") from exc
        self._endpoints = Endpoints(
            authorization=doc["authorization_endpoint"], token=doc["token_endpoint"],
            userinfo=doc["userinfo_endpoint"], jwks=doc["jwks_uri"],
            end_session=doc["end_session_endpoint"],
        )
        return self._endpoints

    def _jwk_client(self) -> PyJWKClient:
        if self._jwks is None:
            self._jwks = PyJWKClient(self.discover().jwks, cache_keys=True)
        return self._jwks

    # -- validation ------------------------------------------------------------

    def validate(self, token: str) -> dict[str, Any]:
        """Verify signature, issuer, audience and expiry. Raises TokenInvalid."""
        try:
            key = self._jwk_client().get_signing_key_from_jwt(token).key
            return jwt.decode(
                token, key, algorithms=["RS256"],
                issuer=self.issuer,
                audience=self.client_id,
                options={"require": ["exp", "iss", "aud"]},
            )
        except Exception as exc:  # noqa: BLE001
            raise TokenInvalid(str(exc)) from exc

    # -- flows -----------------------------------------------------------------

    def authorization_url(self, *, state: str, redirect_uri: str | None = None) -> str:
        """Browser-facing. Built from the pinned issuer, because the browser must reach
        it by the same hostname the tokens will claim."""
        import urllib.parse
        params = {
            "client_id": self.client_id,
            "redirect_uri": redirect_uri or self.callback_url,
            "response_type": "code",
            "scope": "openid profile email",
            "state": state,
        }
        return f"{self.issuer}/protocol/openid-connect/auth?{urllib.parse.urlencode(params)}"

    def logout_url(self, *, id_token: str, post_logout: str) -> str:
        import urllib.parse
        params = {"id_token_hint": id_token, "post_logout_redirect_uri": post_logout}
        return (f"{self.issuer}/protocol/openid-connect/logout"
                f"?{urllib.parse.urlencode(params)}")

    def exchange_code(self, code: str, redirect_uri: str | None = None) -> dict[str, Any]:
        return self._token_request({
            "grant_type": "authorization_code", "code": code,
            "redirect_uri": redirect_uri or self.callback_url,
        })

    def refresh(self, refresh_token: str) -> dict[str, Any]:
        return self._token_request({
            "grant_type": "refresh_token", "refresh_token": refresh_token,
        })

    def end_provider_session(self, refresh_token: str) -> None:
        """Back-channel logout: ends the session at the provider, so a later sign-in
        is a real sign-in rather than a silent re-issue from a surviving provider cookie."""
        url = f"{self.discover().end_session}"
        try:
            httpx.post(url, data={
                "client_id": self.client_id, "client_secret": self.client_secret,
                "refresh_token": refresh_token,
            }, timeout=10.0)
        except Exception:  # noqa: BLE001 -- local session is already gone; do not block sign-out
            pass

    def _token_request(self, data: dict[str, str]) -> dict[str, Any]:
        payload = {"client_id": self.client_id, "client_secret": self.client_secret, **data}
        try:
            r = httpx.post(self.discover().token, data=payload, timeout=15.0)
        except Exception as exc:  # noqa: BLE001
            raise OidcError(f"token endpoint unreachable: {exc}") from exc
        if r.status_code != 200:
            raise OidcError(f"token request refused ({r.status_code}): {r.text[:200]}")
        return r.json()


def roles_from_claims(claims: dict[str, Any]) -> set[str]:
    """Realm roles live in `realm_access.roles`.

    By default Keycloak puts them in the **access** token only and leaves them out of the
    ID token entirely, so code that reads the ID token for identity finds no roles and
    silently admits nobody. The realm seed adds a mapper so both carry them; this reads
    whichever it is given.
    """
    return set(claims.get("realm_access", {}).get("roles", []))
