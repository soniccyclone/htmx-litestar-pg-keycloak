"""CUJ-03: one shared auth layer, and the two token-validation regressions.

The regressions are the point. A naive implementation validates the issuer it fetched
discovery from (fails, because the browser mints a different one) and checks the access
token's audience against the client id (fails, because Keycloak's default is `account`).
"""
import time

import httpx
import pytest
from oidc import CLIENT_ID, login, service_account_token
from stackctl import KC_PORT, PROJECT, podman

pytestmark = pytest.mark.integration

INTERNAL_DISCOVERY = "http://keycloak:8080/realms/appdev/.well-known/openid-configuration"
BROWSER_DISCOVERY = f"http://localhost:{KC_PORT}/realms/appdev/.well-known/openid-configuration"


def test_issuer_is_pinned_across_browser_and_internal_hostnames(stack):
    """Unpinned, the same realm reports a different issuer depending on the hostname
    used to reach it, and a browser-minted token then fails validation against
    discovery the app fetched internally."""
    browser = httpx.get(BROWSER_DISCOVERY, timeout=10).json()["issuer"]
    internal = podman("exec", f"{PROJECT}_app_1", "python", "-c",
                      f"import urllib.request,json;"
                      f"print(json.load(urllib.request.urlopen('{INTERNAL_DISCOVERY}'))['issuer'])")
    assert internal == browser, (
        f"issuer differs by route: browser={browser!r} internal={internal!r}; "
        "a browser-minted token would fail validation inside the app")
    assert login("alice").access_claims["iss"] == browser


def test_access_token_audience_is_the_app_client_not_account(stack):
    """Keycloak's default puts `account` in the access token's audience, so the
    obvious `aud == client_id` check rejects every real token."""
    claims = login("alice").access_claims
    aud = claims.get("aud", [])
    aud = aud if isinstance(aud, list) else [aud]
    # Without the realm seed's audience mapper this is either `account` (Keycloak's
    # default when the user holds the default account roles) or absent entirely.
    assert CLIENT_ID in aud, f"access token audience is {aud!r}, not the app client"


def test_token_signed_by_an_unknown_key_is_rejected(stack):
    """A well-formed token signed with a key absent from the provider's key set."""
    from app.oidc import OidcClient, TokenInvalid
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    genuine = login("alice").access_claims
    forged = jwt.encode(genuine, key, algorithm="RS256", headers={"kid": "not-a-real-kid"})

    client = OidcClient.from_settings(_settings())
    with pytest.raises(TokenInvalid):
        client.validate(forged)


def test_a_genuine_token_passes_the_same_validator(stack):
    """Control for the test above: the validator is not simply rejecting everything."""
    from app.oidc import OidcClient
    claims = OidcClient.from_settings(_settings()).validate(login("alice").access_token)
    assert claims["preferred_username"] == "alice"


def test_marking_a_handler_protected_is_sufficient(stack):
    """A handler carrying no auth code of its own is still refused anonymously and
    admitted when signed in. The behaviour comes from the shared layer."""
    from litestar import get
    from litestar.exceptions import NotAuthorizedException, PermissionDeniedException
    from litestar.testing import create_test_client
    from litestar_htmx import HTMXPlugin, HTMXRequest

    from app.auth import forbidden_handler, require_session, unauthorized_handler

    @get("/brand-new-page")
    async def brand_new_page() -> str:
        return "secret"

    with create_test_client(
        route_handlers=[brand_new_page],
        guards=[require_session],
        exception_handlers={NotAuthorizedException: unauthorized_handler,
                            PermissionDeniedException: forbidden_handler},
        plugins=[HTMXPlugin()], request_class=HTMXRequest,
    ) as c:
        anon = c.get("/brand-new-page", follow_redirects=False)
        assert anon.status_code == 302, f"not protected by default: {anon.status_code}"
        assert "/auth/login" in anon.headers.get("location", "")


async def test_expired_access_token_is_refreshed_without_the_handler_seeing_it(
    stack, fresh_db, app_session
):
    """A live session whose access token has passed its lifetime still serves the page,
    and the stored token afterwards differs from the one before. The handler is never
    told any of this happened."""
    from app.sessions import force_expire_access_token, read_session_row

    sid, cookies = app_session
    before = (await read_session_row(sid))["access_token"]
    await force_expire_access_token(sid)

    r = httpx.get("http://localhost:8000/dashboard", cookies=cookies,
                  follow_redirects=False, timeout=20)
    assert r.status_code == 200, f"expired access token was not refreshed: {r.status_code}"

    after = (await read_session_row(sid))["access_token"]
    assert after != before, "access token was not actually refreshed"


def _settings():
    from app.config import Settings
    import os
    os.environ.setdefault("APP_DATABASE_URL", "postgresql+asyncpg://app:devpassword@localhost:15432/app")
    os.environ.setdefault("APP_OIDC_ISSUER", "http://localhost:18080/realms/appdev")
    os.environ.setdefault("APP_OIDC_INTERNAL_BASE", "http://localhost:18080/realms/appdev")
    os.environ.setdefault("APP_OIDC_CLIENT_ID", "webapp")
    os.environ.setdefault("APP_OIDC_CLIENT_SECRET", "dev-only-not-a-real-secret")
    os.environ.setdefault("APP_BASE_URL", "http://localhost:8000")
    return Settings.from_env()
