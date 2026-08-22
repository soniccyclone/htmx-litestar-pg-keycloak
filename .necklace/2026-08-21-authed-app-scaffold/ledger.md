# Ledger — authed app scaffold

Append-only. Findings, rejected options, judgment calls. `spec.md` holds active design only.

## 2026-08-21 — session opened

Target: whole template from README. Litestar + HTMX + Postgres + Keycloak, containerized,
working user auth on one button press. Greenfield: repo holds README, LICENSE, CLAUDE.md.

### Environment as found

- Python 3.14.7 (linuxbrew), no `uv` on PATH.
- **No Docker.** Podman 5.7.0, rootless. `podman compose` shells out to an external provider,
  `podman-compose` 1.6.0 (`/home/nathan/.local/bin/podman-compose`) — a Python reimplementation,
  not Compose v2 Go. Divergence from Compose v2 is a live risk for the one-press claim; probed below.
- Host: 32 cores, 122 GiB RAM, 75 GiB free. No containers running at session start.

Consequence: "just runs with one button press" has to mean *podman rootless*, not docker. Anything
that assumes a docker socket, `docker compose --wait`, or root-bound ports is out.
