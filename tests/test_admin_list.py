"""CUJ-08: the admin area lists the realm's users, searchable and paged."""
import httpx
import pytest
from oidc import APP, admin_api, browser_login

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def admin_client():
    c = browser_login("alice", start="/")
    yield c
    c.close()


def test_admin_area_lists_realm_users(stack, admin_client):
    r = admin_client.get(f"{APP}/admin/users")
    assert r.status_code == 200, r.text[:300]
    assert "alice" in r.text and "bob" in r.text


def test_user_list_pages_rather_than_returning_everything(stack, admin_client):
    first = admin_client.get(f"{APP}/admin/users/table?page=0")
    assert first.status_code == 200
    rows = first.text.count("<tr>") - 1  # minus the header row
    assert rows == 10, f"expected one page of 10, got {rows}"
    assert "page=1" in first.text, "no way to reach the next page"

    second = admin_client.get(f"{APP}/admin/users/table?page=1")
    assert second.status_code == 200
    assert second.text != first.text, "page 2 is identical to page 1"


def test_search_narrows_the_list_to_matching_users(stack, admin_client):
    r = admin_client.get(f"{APP}/admin/users/table?q=ali")
    assert r.status_code == 200
    assert "alice" in r.text
    assert "bob" not in r.text


def test_user_list_reads_from_the_provider_not_a_local_table(stack, admin_client):
    """Create a user directly in the provider, bypassing the app entirely. It must
    appear with no sync step. A local mirror would fail this."""
    created = admin_api("POST", "/users", json={
        "username": "ghost", "enabled": True, "email": "ghost@example.test",
        "firstName": "Ghost", "lastName": "Direct"})
    assert created.status_code == 201, created.text[:200]
    try:
        r = admin_client.get(f"{APP}/admin/users/table?q=ghost")
        assert "ghost" in r.text, "app did not see a user created directly in the provider"
    finally:
        uid = admin_api("GET", "/users?username=ghost").json()[0]["id"]
        admin_api("DELETE", f"/users/{uid}")
