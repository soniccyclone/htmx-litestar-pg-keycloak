"""CUJ-11: restart preserves, reset discards. CUJ-12: fail loudly."""
import json
import subprocess
import time
from pathlib import Path

import pytest
from oidc import APP, admin_api, browser_login
from stackctl import DISCOVERY, ROOT, http_status, make

pytestmark = pytest.mark.integration

SEED = ROOT / "deploy" / "realm" / "appdev-realm.json"


# -- CUJ-11 ------------------------------------------------------------------

def test_restart_preserves_users_created_through_the_admin_area(stack):
    c = browser_login("alice", start="/")
    c.post(f"{APP}/admin/users", data={"username": "survivor", "email": "s@example.test",
                                       "first_name": "Sur", "last_name": "Vivor"})
    c.close()
    assert admin_api("GET", "/users?username=survivor").json(), "user was not created"

    assert make("down").returncode == 0
    assert make("up").returncode == 0

    found = admin_api("GET", "/users?username=survivor").json()
    assert found, "a user created through the admin area did not survive a restart"
    admin_api("DELETE", f"/users/{found[0]['id']}")


def test_warm_restart_is_materially_faster_than_a_cold_one(stack):
    """Cold start is ~22s (schema creation plus configuration); warm should be a fraction
    of that. If a warm restart is as slow as a cold one, the volume is not being reused."""
    make("down")
    t0 = time.monotonic()
    assert make("up").returncode == 0
    warm = time.monotonic() - t0
    assert http_status(DISCOVERY) == 200
    assert warm < 20, f"warm restart took {warm:.1f}s; the volume is probably not being reused"


def test_editing_the_seed_has_no_effect_without_a_reset(stack):
    """Keycloak skips the import when the realm exists, so a seed edit is inert. That is
    the provider's behaviour and we keep it -- but `make up` must say so rather than
    leaving the operator to wonder."""
    original = SEED.read_text()
    doc = json.loads(original)
    doc["users"].append({"username": "seedghost", "enabled": True,
                         "email": "seedghost@example.test", "firstName": "Seed",
                         "lastName": "Ghost"})
    SEED.write_text(json.dumps(doc, indent=2) + "\n")
    try:
        r = make("up")
        assert r.returncode == 0
        assert not admin_api("GET", "/users?username=seedghost").json(), \
            "seed edit unexpectedly applied to an existing volume"
        assert "[warn]" in r.stdout and "make reset" in r.stdout, \
            f"no warning that the seed had changed:\n{r.stdout}"
    finally:
        SEED.write_text(original)
        make("up")


def test_reset_returns_the_realm_to_the_seeded_baseline(stack):
    c = browser_login("alice", start="/")
    c.post(f"{APP}/admin/users", data={"username": "doomed", "email": "d@example.test"})
    c.close()
    assert admin_api("GET", "/users?username=doomed").json()

    assert make("reset").returncode == 0
    assert make("up").returncode == 0

    assert not admin_api("GET", "/users?username=doomed").json(), "reset kept a created user"
    assert admin_api("GET", "/users?username=alice").json(), "reset lost the seeded accounts"


# -- CUJ-12 ------------------------------------------------------------------

def test_missing_required_configuration_aborts_startup(monkeypatch):
    from app.config import ConfigError, Settings

    for var in ("APP_DATABASE_URL", "APP_OIDC_ISSUER", "APP_OIDC_CLIENT_SECRET"):
        monkeypatch.setenv("APP_DATABASE_URL", "postgresql+asyncpg://app:x@localhost:15432/app")
        monkeypatch.setenv("APP_OIDC_ISSUER", "http://localhost:18080/realms/appdev")
        monkeypatch.setenv("APP_OIDC_INTERNAL_BASE", "http://localhost:18080/realms/appdev")
        monkeypatch.setenv("APP_OIDC_CLIENT_ID", "webapp")
        monkeypatch.setenv("APP_OIDC_CLIENT_SECRET", "dev-only-not-a-real-secret")
        monkeypatch.setenv("APP_BASE_URL", "http://localhost:8000")
        monkeypatch.delenv(var, raising=False)
        with pytest.raises(ConfigError) as caught:
            Settings.from_env()
        assert var in str(caught.value), f"the error does not name {var}"


async def test_unreachable_database_aborts_startup(stack):
    from app import db
    from app.main import _verify_dependencies
    from litestar.datastructures import State
    from app.config import Settings
    from app.oidc import OidcClient

    settings = _settings(database="postgresql+asyncpg://app:devpassword@127.0.0.1:1/app")
    db._engine = None
    db._sessionmaker = None
    db.init_engine(settings.database_url)
    fake = _FakeApp(State({"settings": settings, "oidc": OidcClient.from_settings(settings)}))
    with pytest.raises(RuntimeError, match="cannot reach the database"):
        await _verify_dependencies(fake)
    db._engine = None
    db._sessionmaker = None


async def test_unreachable_provider_aborts_startup(stack):
    from app import db
    from app.main import _verify_dependencies
    from litestar.datastructures import State
    from app.oidc import OidcClient

    settings = _settings(issuer_base="http://127.0.0.1:1/realms/appdev")
    db._engine = None
    db._sessionmaker = None
    db.init_engine(settings.database_url)
    fake = _FakeApp(State({"settings": settings, "oidc": OidcClient.from_settings(settings)}))
    with pytest.raises(RuntimeError, match="cannot reach the identity provider"):
        await _verify_dependencies(fake)
    await db.engine().dispose()
    db._engine = None
    db._sessionmaker = None


def test_changed_seed_against_an_existing_volume_warns_on_startup(stack):
    """Same warning as CUJ-11, asserted from the operator's side: the message names the
    command that would apply the change."""
    result = subprocess.run(["./scripts/seed-drift.sh", "record"], cwd=ROOT,
                            capture_output=True, text=True)
    assert result.returncode == 0
    original = SEED.read_text()
    SEED.write_text(original.replace('"realm": "appdev"', '"realm": "appdev" '))
    try:
        check = subprocess.run(["./scripts/seed-drift.sh", "check"], cwd=ROOT,
                               capture_output=True, text=True)
        assert "[warn]" in check.stdout
        assert "make reset" in check.stdout
    finally:
        SEED.write_text(original)


class _FakeApp:
    def __init__(self, state):
        self.state = state


def _settings(*, database: str | None = None, issuer_base: str | None = None):
    import os
    from app.config import Settings
    env = {
        "APP_DATABASE_URL": database or "postgresql+asyncpg://app:devpassword@localhost:15432/app",
        "APP_OIDC_ISSUER": "http://localhost:18080/realms/appdev",
        "APP_OIDC_INTERNAL_BASE": issuer_base or "http://localhost:18080/realms/appdev",
        "APP_OIDC_CLIENT_ID": "webapp",
        "APP_OIDC_CLIENT_SECRET": "dev-only-not-a-real-secret",
        "APP_BASE_URL": "http://localhost:8000",
    }
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        return Settings.from_env()
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
