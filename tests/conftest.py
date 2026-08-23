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
