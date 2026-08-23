"""CUJ-01: one command up, one command down."""
import pytest
from stackctl import (ALL_PORTS, DISCOVERY, LOGIN_PAGE, container_log, containers,
                      health_of, http_status, make, networks, port_open)

pytestmark = pytest.mark.integration


def test_up_returns_only_when_login_page_is_actually_servable():
    """`make up` must block until the stack can serve a login -- not merely until
    compose has returned. Measured: compose up returns after ~4.5s, Keycloak is
    ready at ~22s. No polling here on purpose: that gap is the bug."""
    make("reset")
    r = make("up")
    assert r.returncode == 0, f"make up failed:\n{r.stdout}\n{r.stderr}"
    assert http_status(DISCOVERY) == 200, "discovery not servable the instant `make up` returned"
    assert http_status(LOGIN_PAGE) == 200, "login page not servable the instant `make up` returned"


def test_up_is_idempotent_when_already_running():
    r = make("up")
    assert r.returncode == 0, f"second `make up` failed:\n{r.stdout}\n{r.stderr}"
    assert http_status(DISCOVERY) == 200


def test_app_service_waits_for_provider_health_not_just_start():
    """Ordering must be gated on health, not start. If it is not, the app races the
    provider and its log carries connection failures."""
    assert health_of("keycloak") == "healthy"
    assert health_of("db") == "healthy"
    log = container_log("app").lower()
    for bad in ("connection refused", "could not connect", "name or service not known"):
        assert bad not in log, f"app log shows it raced its dependencies: {bad!r}"


def test_down_leaves_no_containers_networks_or_ports():
    r = make("down")
    assert r.returncode == 0, f"make down failed:\n{r.stdout}\n{r.stderr}"
    assert containers() == [], f"containers survived `make down`: {containers()}"
    assert networks() == [], f"networks survived `make down`: {networks()}"
    still = [p for p in ALL_PORTS if port_open(p)]
    assert still == [], f"ports still listening after `make down`: {still}"
