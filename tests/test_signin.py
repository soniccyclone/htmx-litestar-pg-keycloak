"""CUJ-04: sign in and land back where you asked. CUJ-05: the page greets you."""
import httpx
import pytest
from oidc import APP, browser_login

pytestmark = pytest.mark.integration


def test_anonymous_browser_request_redirects_to_provider_login(stack):
    r = httpx.get(f"{APP}/dashboard", follow_redirects=False, timeout=15)
    assert r.status_code == 302
    assert "/auth/login" in r.headers["location"]

    r2 = httpx.get(f"{APP}{r.headers['location']}", follow_redirects=False, timeout=15)
    assert r2.status_code == 302
    loc = r2.headers["location"]
    assert "/protocol/openid-connect/auth" in loc
    assert "client_id=webapp" in loc


def test_sign_in_returns_user_to_originally_requested_page(stack):
    c = browser_login("alice", start="/dashboard")
    landed = c.get(f"{APP}/dashboard", follow_redirects=False)
    assert landed.status_code == 200
    c.close()


def test_callback_rejects_a_mismatched_state(stack):
    with httpx.Client(follow_redirects=False, timeout=15) as c:
        c.get(f"{APP}/auth/login")  # mints a state cookie
        r = c.get(f"{APP}/auth/callback", params={"code": "irrelevant", "state": "not-the-one"})
    assert r.status_code == 400
    assert "app_session" not in r.cookies


def test_callback_rejects_a_replayed_code(stack):
    """The provider refuses a second exchange of the same code."""
    import re, urllib.parse
    c = httpx.Client(follow_redirects=False, timeout=25)
    c.get(f"{APP}/dashboard")
    r = c.get(f"{APP}/auth/login?next=%2Fdashboard")
    page = c.get(r.headers["location"])
    action = (re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text)
              or re.search(r'action="([^"]+)"', page.text))
    cookie_header = "; ".join(f"{k}={v}" for k, v in c.cookies.items())
    posted = c.post(action.group(1).replace("&amp;", "&"),
                    data={"username": "alice", "password": "devpassword"},
                    headers={"Cookie": cookie_header})
    callback_url = posted.headers["location"]

    first = c.get(callback_url)
    assert first.status_code == 302, "first callback should succeed"

    replay = c.get(callback_url)
    assert replay.status_code == 400, f"replayed code was accepted ({replay.status_code})"
    c.close()


def test_landing_page_greets_the_signed_in_user_by_name(stack):
    c = browser_login("alice", start="/")
    body = c.get(f"{APP}/").text
    assert "Alice" in body, f"greeting does not name the user: {body[:200]}"
    c.close()


def test_landing_page_is_refused_when_signed_out(stack):
    r = httpx.get(f"{APP}/", follow_redirects=False, timeout=15)
    assert r.status_code == 302
    assert "/auth/login" in r.headers["location"]
