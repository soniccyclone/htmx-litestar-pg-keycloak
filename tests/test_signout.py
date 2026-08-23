"""CUJ-07: sign-out ends the provider's session too."""
import httpx
import pytest
from oidc import APP, browser_login

pytestmark = pytest.mark.integration


async def test_sign_out_discards_the_local_session(stack, fresh_db):
    from app.sessions import read_session_row

    c = browser_login("alice")
    sid = c.cookies.get("app_session")
    assert await read_session_row(sid) is not None

    c.get(f"{APP}/auth/logout")
    assert await read_session_row(sid) is None, "session row survived sign-out"

    after = httpx.get(f"{APP}/dashboard", cookies={"app_session": sid},
                      follow_redirects=False, timeout=15)
    assert after.status_code == 302
    c.close()


def test_sign_out_ends_the_provider_session_too(stack):
    """After sign-out the provider must present a login page again, rather than silently
    re-issuing a session from a surviving provider cookie."""
    c = browser_login("alice")
    c.get(f"{APP}/auth/logout")

    r = c.get(f"{APP}/dashboard", follow_redirects=False)
    assert r.status_code == 302
    r = c.get(f"{APP}{r.headers['location']}", follow_redirects=False)
    kc = c.get(r.headers["location"])
    assert kc.status_code == 200
    assert "kc-form-login" in kc.text, "provider re-authenticated silently; SSO session survived"
    c.close()


def test_sign_out_is_safe_when_already_signed_out(stack):
    r = httpx.get(f"{APP}/auth/logout", follow_redirects=False, timeout=15)
    assert r.status_code == 302
