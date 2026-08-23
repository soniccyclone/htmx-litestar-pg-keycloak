"""CUJ-09: an admin manages a user's whole lifecycle, and each change lands immediately."""
import httpx
import pytest
from oidc import APP, admin_api, browser_login, login, login_fails

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def admin_client():
    c = browser_login("alice", start="/")
    yield c
    c.close()


@pytest.fixture
def temp_user(admin_client):
    """A user created through the admin area, removed afterwards however the test ends."""
    name = "probeuser"
    _purge(name)
    r = admin_client.post(f"{APP}/admin/users", data={
        "username": name, "email": f"{name}@example.test",
        "first_name": "Probe", "last_name": "User", "password": "devpassword"})
    assert r.status_code in (200, 201), r.text[:300]
    uid = _find(name)
    assert uid, "user was not created"
    yield name, uid
    _purge(name)


def _find(username: str) -> str | None:
    found = admin_api("GET", f"/users?username={username}").json()
    return found[0]["id"] if found else None


def _purge(username: str) -> None:
    uid = _find(username)
    if uid:
        admin_api("DELETE", f"/users/{uid}")


def test_admin_creates_a_user_who_can_then_sign_in(stack, temp_user):
    name, _ = temp_user
    tokens = login(name)
    assert tokens.access_claims["preferred_username"] == name


def test_editing_one_field_leaves_the_others_intact(stack, admin_client, temp_user):
    name, uid = temp_user
    before = admin_api("GET", f"/users/{uid}").json()

    r = admin_client.post(f"{APP}/admin/users/{uid}/edit", data={"last_name": "Renamed"})
    assert r.status_code == 200, r.text[:200]

    after = admin_api("GET", f"/users/{uid}").json()
    assert after["lastName"] == "Renamed"
    for field in ("username", "email", "firstName", "enabled"):
        assert after[field] == before[field], f"{field} was clobbered by a partial edit"


def test_disabling_a_user_prevents_sign_in_and_enabling_restores_it(stack, admin_client, temp_user):
    name, uid = temp_user
    admin_client.post(f"{APP}/admin/users/{uid}/disable")
    assert admin_api("GET", f"/users/{uid}").json()["enabled"] is False
    assert login_fails(name), "a disabled user could still sign in"

    admin_client.post(f"{APP}/admin/users/{uid}/enable")
    assert admin_api("GET", f"/users/{uid}").json()["enabled"] is True
    assert login(name).access_claims["preferred_username"] == name


def test_granting_the_admin_role_admits_the_user_to_the_admin_area(stack, admin_client, temp_user):
    name, uid = temp_user

    plain = browser_login(name)
    assert plain.get(f"{APP}/admin/users").status_code == 403
    plain.close()

    admin_client.post(f"{APP}/admin/users/{uid}/role/grant")
    promoted = browser_login(name)
    assert promoted.get(f"{APP}/admin/users").status_code == 200
    promoted.close()

    admin_client.post(f"{APP}/admin/users/{uid}/role/revoke")
    demoted = browser_login(name)
    assert demoted.get(f"{APP}/admin/users").status_code == 403
    demoted.close()


def test_forced_sign_out_invalidates_the_users_active_session(stack, admin_client, temp_user):
    name, uid = temp_user
    victim = browser_login(name)
    assert victim.get(f"{APP}/dashboard", follow_redirects=False).status_code == 200

    admin_client.post(f"{APP}/admin/users/{uid}/logout")

    after = victim.get(f"{APP}/dashboard", follow_redirects=False)
    assert after.status_code == 302, "session survived an admin-forced sign-out"
    victim.close()


def test_deleting_a_user_removes_them_from_the_list(stack, admin_client, temp_user):
    name, uid = temp_user
    admin_client.post(f"{APP}/admin/users/{uid}/delete")
    assert _find(name) is None
    assert login_fails(name), "a deleted user could still sign in"
    listing = admin_client.get(f"{APP}/admin/users/table?q={name}")
    body = listing.text.split("<tbody>")[1].split("</tbody>")[0]
    assert name not in body, "deleted user still appears in the table"
    assert "No users match" in body


def test_password_reset_requires_the_user_to_set_a_new_one(stack, admin_client, temp_user):
    name, uid = temp_user
    r = admin_client.post(f"{APP}/admin/users/{uid}/reset-password",
                          data={"password": "temporary123"})
    assert r.status_code == 200

    # A temporary credential forces an update before the flow can complete, so the
    # provider does not hand back an authorization code.
    assert login_fails(name, "temporary123"), "temporary password did not force an update"
