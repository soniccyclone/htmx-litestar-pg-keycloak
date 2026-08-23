import pytest
from stackctl import DISCOVERY, health_of, http_status, make


@pytest.fixture(scope="session")
def stack():
    """Ensure the compose stack is up. `make up` is idempotent and warm-starts in
    seconds, so this is cheap when something already brought it up."""
    if not all(health_of(s) == "healthy" for s in ("db", "keycloak", "app")):
        r = make("up")
        assert r.returncode == 0, f"make up failed:\n{r.stdout}\n{r.stderr}"
    assert http_status(DISCOVERY) == 200
    return True


@pytest.fixture
def app_session(stack):
    """A real signed-in session established through the app's own routes."""
    from oidc import browser_login
    c = browser_login("alice")
    sid = c.cookies.get("app_session")
    yield sid, {"app_session": sid}
    c.close()


@pytest.fixture
async def fresh_db():
    """Reset the module-level engine so it is created inside *this* test's event loop.

    asyncpg binds connections to the loop that opened them; a cached engine from an
    earlier test's loop raises 'Event loop is closed' on teardown.
    """
    import os
    from app import db
    db._engine = None
    db._sessionmaker = None
    os.environ.setdefault(
        "APP_DATABASE_URL", "postgresql+asyncpg://app:devpassword@localhost:15432/app")
    yield
    if db._engine is not None:
        await db._engine.dispose()
    db._engine = None
    db._sessionmaker = None
