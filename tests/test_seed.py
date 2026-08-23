"""CUJ-02: the realm, role, and accounts exist on first boot."""
import pytest
from oidc import admin_api, login
from stackctl import DISCOVERY, http_status
import httpx

pytestmark = pytest.mark.integration


def test_seeded_realm_exists_after_first_boot(stack):
    r = httpx.get(DISCOVERY, timeout=10)
    assert r.status_code == 200
    assert r.json()["issuer"] == "http://localhost:18080/realms/appdev"


def test_seeded_admin_and_plain_accounts_can_both_sign_in(stack):
    alice = login("alice")
    bob = login("bob")
    assert "app-admin" in alice.access_claims["realm_access"]["roles"]
    assert "app-admin" not in bob.access_claims.get("realm_access", {}).get("roles", [])


def test_service_account_grant_is_scoped_not_administrative(stack):
    assert admin_api("GET", "/users?max=1").status_code == 200
    refused = admin_api("POST", "/clients", json={"clientId": "sneaky"})
    assert refused.status_code == 403, "service account should not be able to create clients"


def test_seed_contains_enough_users_to_page(stack):
    count = admin_api("GET", "/users/count").json()
    assert count > 10, f"seed has only {count} users; paging cannot be demonstrated"
