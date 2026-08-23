"""CUJ-10: a non-admin is refused the admin area, not merely shown less of it."""
import pytest
from oidc import APP, browser_login, login

pytestmark = pytest.mark.integration

ADMIN_ACTIONS = [
    ("GET", "/admin/users"),
    ("GET", "/admin/users/table"),
    ("POST", "/admin/users"),
    ("POST", "/admin/users/any-id/edit"),
    ("POST", "/admin/users/any-id/enable"),
    ("POST", "/admin/users/any-id/disable"),
    ("POST", "/admin/users/any-id/reset-password"),
    ("POST", "/admin/users/any-id/role/grant"),
    ("POST", "/admin/users/any-id/role/revoke"),
    ("POST", "/admin/users/any-id/logout"),
    ("POST", "/admin/users/any-id/delete"),
]


@pytest.fixture(scope="module")
def plain_client():
    c = browser_login("bob", start="/")
    yield c
    c.close()


def test_direct_request_to_admin_area_is_refused_for_non_admins(stack, plain_client):
    r = plain_client.get(f"{APP}/admin/users")
    assert r.status_code == 403, f"non-admin reached the admin area ({r.status_code})"
    for leak in ("alice", "carol", "@example.test"):
        assert leak not in r.text, f"refusal response leaked user data: {leak!r}"


def test_admin_role_is_read_from_a_token_that_actually_carries_it(stack):
    """By default Keycloak puts realm roles in the access token only and leaves them out
    of the ID token entirely, so an implementation reading the ID token for identity
    finds no roles and admits nobody. The seed's mapper puts them in both."""
    alice = login("alice")
    assert "app-admin" in alice.access_claims["realm_access"]["roles"]
    assert "app-admin" in alice.id_claims.get("realm_access", {}).get("roles", []), \
        "ID token carries no roles; a gate reading it would admit nobody"

    admin = browser_login("alice", start="/")
    assert admin.get(f"{APP}/admin/users").status_code == 200
    admin.close()


def test_admin_navigation_entry_is_absent_for_non_admins(stack, plain_client):
    body = plain_client.get(f"{APP}/").text
    assert "/admin/users" not in body, "admin link rendered for a non-admin"


def test_admin_navigation_entry_is_present_for_admins(stack):
    c = browser_login("alice", start="/")
    assert "/admin/users" in c.get(f"{APP}/").text
    c.close()


@pytest.mark.parametrize("method,path", ADMIN_ACTIONS)
def test_every_admin_action_is_refused_for_non_admins_not_just_the_index(
    stack, plain_client, method, path
):
    r = plain_client.request(method, f"{APP}{path}", data={})
    assert r.status_code == 403, f"{method} {path} returned {r.status_code} for a non-admin"
