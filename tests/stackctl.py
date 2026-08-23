"""Helpers for driving the real stack from tests. Not a fixture module -- plain functions,
so a test can call `up()` and then assert on what happened immediately afterwards."""
from __future__ import annotations
import json, socket, subprocess, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "authscaffold"
APP_PORT, KC_PORT, KC_MGMT_PORT, DB_PORT = 8000, 18080, 19000, 15432
ALL_PORTS = (APP_PORT, KC_PORT, KC_MGMT_PORT, DB_PORT)


def make(target: str, timeout: int = 400) -> subprocess.CompletedProcess:
    return subprocess.run(["make", target], cwd=ROOT, capture_output=True, text=True, timeout=timeout)


def podman(*args: str) -> str:
    return subprocess.run(["podman", *args], capture_output=True, text=True, timeout=60).stdout.strip()


def containers() -> list[str]:
    out = podman("ps", "-a", "--filter", f"label=io.podman.compose.project={PROJECT}", "--format", "{{.Names}}")
    named = [n for n in out.splitlines() if n]
    if named:
        return named
    allc = podman("ps", "-a", "--format", "{{.Names}}").splitlines()
    return [n for n in allc if n.startswith(f"{PROJECT}_")]


def networks() -> list[str]:
    return [n for n in podman("network", "ls", "--format", "{{.Name}}").splitlines() if PROJECT in n]


def port_open(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket() as s:
        s.settimeout(1.0)
        return s.connect_ex((host, port)) == 0


def http_status(url: str, timeout: float = 5.0) -> int:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def health_of(service: str) -> str:
    name = f"{PROJECT}_{service}_1"
    out = podman("inspect", name, "--format", "{{.State.Health.Status}}")
    return out or "unknown"


def container_log(service: str) -> str:
    name = f"{PROJECT}_{service}_1"
    p = subprocess.run(["podman", "logs", name], capture_output=True, text=True, timeout=60)
    return p.stdout + p.stderr


DISCOVERY = f"http://localhost:{KC_PORT}/realms/appdev/.well-known/openid-configuration"
LOGIN_PAGE = (f"http://localhost:{KC_PORT}/realms/appdev/protocol/openid-connect/auth"
              f"?client_id=webapp&redirect_uri=http%3A%2F%2Flocalhost%3A{APP_PORT}%2Fauth%2Fcallback"
              f"&response_type=code&scope=openid")
