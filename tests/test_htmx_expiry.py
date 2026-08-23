"""CUJ-06: the htmx control keeps working, and never dies silently.

The naive implementation answers an htmx request with a 302 to the provider. The XHR
follows it cross-origin, the provider sends no CORS headers, the browser blocks the read,
and htmx swaps nothing -- the user clicks and nothing happens, with no error anywhere.
"""
import httpx
import pytest
from oidc import APP, browser_login

pytestmark = pytest.mark.integration

FRAGMENT = f"{APP}/fragments/greeting"


async def test_htmx_request_with_expired_access_token_returns_the_fragment(
    stack, fresh_db, app_session
):
    from app.sessions import force_expire_access_token

    sid, cookies = app_session
    await force_expire_access_token(sid)

    r = httpx.get(FRAGMENT, cookies=cookies, headers={"HX-Request": "true"},
                  follow_redirects=False, timeout=20)
    assert r.status_code == 200, f"expired token killed the htmx call: {r.status_code}"
    assert "Hello" in r.text
    assert "hx-redirect" not in {k.lower() for k in r.headers}


def test_htmx_request_with_dead_session_returns_hx_redirect_not_a_302(stack):
    """Three assertions, because all three are what htmx needs: 200 so htmx reads the
    response at all, HX-Redirect so it navigates, and no Location so nothing else acts."""
    r = httpx.get(FRAGMENT, headers={"HX-Request": "true"},
                  follow_redirects=False, timeout=15)
    assert r.status_code == 200, f"htmx got {r.status_code}; a 3xx here is the dead click"
    assert "hx-redirect" in {k.lower() for k in r.headers}, "no HX-Redirect: htmx will do nothing"
    assert "location" not in {k.lower() for k in r.headers}, "Location must be absent"
    assert "/auth/login" in r.headers["hx-redirect"]


def test_browser_navigation_with_dead_session_still_returns_a_302(stack):
    r = httpx.get(FRAGMENT, follow_redirects=False, timeout=15)
    assert r.status_code == 302
    assert "location" in {k.lower() for k in r.headers}
    assert "hx-redirect" not in {k.lower() for k in r.headers}


def test_the_two_shapes_come_from_one_shared_layer(stack):
    """Two different protected paths, neither carrying auth code, exhibit both shapes."""
    for path in ("/dashboard", "/fragments/greeting"):
        browser = httpx.get(f"{APP}{path}", follow_redirects=False, timeout=15)
        htmx = httpx.get(f"{APP}{path}", headers={"HX-Request": "true"},
                         follow_redirects=False, timeout=15)
        assert browser.status_code == 302, path
        assert htmx.status_code == 200, path
        assert "hx-redirect" in {k.lower() for k in htmx.headers}, path
