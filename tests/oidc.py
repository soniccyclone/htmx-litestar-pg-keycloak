"""Drives the real authorization-code flow against the running provider.

Used by every test that needs a genuinely signed-in user. It performs the same
steps a browser would: fetch the login page, post credentials, follow the callback,
exchange the code.
"""
from __future__ import annotations

import base64
import json
import re
import urllib.parse
from dataclasses import dataclass

import httpx

from stackctl import APP_PORT, KC_PORT

REALM_BASE = f"http://localhost:{KC_PORT}/realms/appdev"
TOKEN_URL = f"{REALM_BASE}/protocol/openid-connect/token"
AUTH_URL = f"{REALM_BASE}/protocol/openid-connect/auth"
CLIENT_ID = "webapp"
CLIENT_SECRET = "dev-only-not-a-real-secret"
REDIRECT_URI = f"http://localhost:{APP_PORT}/auth/callback"


def decode_claims(token: str) -> dict:
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))


@dataclass
class Tokens:
    access_token: str
    id_token: str
    refresh_token: str

    @property
    def access_claims(self) -> dict:
        return decode_claims(self.access_token)

    @property
    def id_claims(self) -> dict:
        return decode_claims(self.id_token)


def login(username: str, password: str = "devpassword",
          redirect_uri: str = REDIRECT_URI) -> Tokens:
    """Full auth-code flow. Raises if any step fails."""
    with httpx.Client(follow_redirects=False, timeout=20.0) as c:
        page = c.get(AUTH_URL, params={
            "client_id": CLIENT_ID, "redirect_uri": redirect_uri,
            "response_type": "code", "scope": "openid profile email", "state": "test",
        })
        page.raise_for_status()
        action = (re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text)
                  or re.search(r'action="([^"]+)"', page.text))
        assert action, "no login form on the provider's login page"
        form_url = action.group(1).replace("&amp;", "&")

        # Keycloak marks its login cookies Secure; SameSite=None. Browsers send those
        # over http://localhost because localhost is a trustworthy origin, but Python's
        # http.cookiejar applies the plain RFC rule and refuses -- the POST would arrive
        # with no Cookie header at all and Keycloak answers 400. Forward them by hand.
        cookie_header = "; ".join(f"{k}={v}" for k, v in c.cookies.items())
        posted = c.post(form_url, data={"username": username, "password": password},
                        headers={"Cookie": cookie_header})
        location = posted.headers.get("location", "")
        assert "code=" in location, f"login did not yield a code (status {posted.status_code})"
        code = urllib.parse.parse_qs(urllib.parse.urlparse(location).query)["code"][0]

        tok = c.post(TOKEN_URL, data={
            "grant_type": "authorization_code", "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET, "code": code, "redirect_uri": redirect_uri,
        })
        tok.raise_for_status()
        d = tok.json()
        return Tokens(d["access_token"], d["id_token"], d["refresh_token"])


def login_fails(username: str, password: str = "devpassword") -> bool:
    """True when the provider refuses the credentials."""
    try:
        login(username, password)
        return False
    except Exception:
        return True


def service_account_token() -> str:
    with httpx.Client(timeout=20.0) as c:
        r = c.post(TOKEN_URL, data={
            "grant_type": "client_credentials",
            "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
        })
        r.raise_for_status()
        return r.json()["access_token"]


def admin_api(method: str, path: str, token: str | None = None, **kw) -> httpx.Response:
    token = token or service_account_token()
    with httpx.Client(timeout=20.0) as c:
        return c.request(method, f"http://localhost:{KC_PORT}/admin/realms/appdev{path}",
                         headers={"Authorization": f"Bearer {token}"}, **kw)


APP = f"http://localhost:{APP_PORT}"


def browser_login(username: str, password: str = "devpassword",
                  start: str = "/dashboard") -> httpx.Client:
    """Sign in the way a browser does, through the app's own routes.

    Returns a client carrying the app's session cookie. Keycloak's cookies are
    Secure/SameSite=None and Python's cookiejar will not send them over plain HTTP, so
    they are forwarded by hand at the one step that needs them.
    """
    c = httpx.Client(follow_redirects=False, timeout=25.0)

    r = c.get(f"{APP}{start}")
    assert r.status_code == 302, f"expected a redirect to login, got {r.status_code}"

    r = c.get(f"{APP}{r.headers['location']}")
    assert r.status_code == 302, f"login route did not redirect: {r.status_code}"

    kc_url = r.headers["location"]
    page = c.get(kc_url)
    page.raise_for_status()
    action = (re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text)
              or re.search(r'action="([^"]+)"', page.text))
    form_url = action.group(1).replace("&amp;", "&")
    cookie_header = "; ".join(f"{k}={v}" for k, v in c.cookies.items())

    posted = c.post(form_url, data={"username": username, "password": password},
                    headers={"Cookie": cookie_header})
    assert "code=" in posted.headers.get("location", ""), (
        f"provider did not issue a code (status {posted.status_code})")

    cb = c.get(posted.headers["location"])
    assert cb.status_code == 302, f"callback failed ({cb.status_code}): {cb.text[:200]}"
    assert c.cookies.get("app_session"), "no app session cookie was set"
    return c
