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

### Process correction

First commit landed on `main`. Moved to branch `necklace/authed-app-scaffold`; `main` reset to
8263436 == `origin/main`. Nothing was pushed. Cause: necklace-spec's "commit as you go" got applied
before checking the current branch. Standing rule is branch-first. Correction: branch creation is
part of creating the planning directory, so no commit can land on main.

### Scope sharpened (user, mid-session)

The deliverable app is deliberately thin, but not trivial:

- authenticated user lands on a page that says hello;
- an **admin plane**, visible only to admin-role users, with **full user management**.

This is a scaffold meant to be copied into future toy apps, so the seams matter more than the
features. The admin console requirement raises the central design fork of the whole project:
Keycloak already ships a full user management console. Either our admin plane fronts the Keycloak
Admin REST API, or we mirror users into Postgres and manage them there. Probed below — this is the
decision the spec exists to make.

## Findings — dependency surface (probed, not read)

### Litestar 2.24.0 ships no OIDC relying party

`pip install 'litestar[standard]'` on Python 3.14.7: clean cp314 wheels throughout, no source
builds. Litestar 2.24.0, litestar-htmx 0.5.0 pulled in as a first-party extra.

Grepped the installed package for `oidc|openid|well-known|authorization_code|token_endpoint`:
8 hits, **all in `litestar/openapi/`** — OpenAPI spec metadata describing OAuth flows, not an
implementation. `litestar/security/` contains exactly `base.py`, `jwt/`, `session_auth/`.

So Litestar gives us session middleware and a JWT *verification* scaffold. The entire relying-party
dance — discovery, auth-code + PKCE, code->token exchange, JWKS fetch, signature verification,
refresh, RP-initiated logout — is ours to write or to take from a library.

Also: `litestar.security.jwt` hard-imports `jwt` (PyJWT), which `[standard]` does **not** install:
`ModuleNotFoundError: No module named 'jwt'`. PyJWT is an explicit dependency, and its `PyJWKClient`
is the piece that fetches Keycloak's JWKS.

Session stores available: `file, memory, redis, valkey`. **No Postgres store.** Server-side sessions
backed by the Postgres we already run means writing a `Store` subclass; the alternatives are
client-side signed cookies (no new infra) or a Redis container (new infra, cuts against one-press).

`litestar_htmx` exposes `ClientRedirect`, `HXLocation`, `Retarget`, `Reswap`, `TriggerEvent`,
`HTMXRequest`. `ClientRedirect` is the documented escape hatch for the redirect problem below.

### Keycloak 26.4.7 cold start: 22.1s

`repl/time-coldstart.sh` against `repl/compose-probe.yml`, cold volume, rootless podman:

```
compose-up-returned:  4.5s
keycloak-ready:      22.1s   (curl /health/ready on the management port)
```

Of that, 6.4s is Quarkus augmentation on every `start-dev` boot ("Quarkus augmentation completed in
6368ms"), and ~5s is Liquibase creating the schema in an empty Postgres. A pre-built image
(`kc.sh build` at image build time) would remove the augmentation cost; the schema cost is one-time
per volume. 22s is the honest number for "one button press" on a cold machine.

### podman-compose 1.6.0 honors `depends_on: condition: service_healthy`

This was the risk in not having Compose v2. It works: Postgres reached `(healthy)` before Keycloak
started, and Keycloak's log shows **zero** connection-refused/retry lines. Ordering does not need to
be hand-rolled into entrypoint wait loops.

Health endpoint is on the **management port 9000**, not 8080: `/health/ready`, enabled with
`--health-enabled=true`. Admin bootstrap env vars are `KC_BOOTSTRAP_ADMIN_USERNAME` /
`KC_BOOTSTRAP_ADMIN_PASSWORD` (the old `KEYCLOAK_ADMIN` pair is gone in 26.x).

One Postgres instance, two databases (`app`, `keycloak`), the second created by an initdb script
(`repl/initdb/01-keycloak-db.sh`). Keycloak never shares a schema with the app.

### THE FORK: admin plane fronts the Admin REST API — no user mirror

The question the spec exists to answer. Probed with `repl/admin-api-crud.sh`: a **confidential
client with a service account**, granted only `view-realm, view-users, query-users, query-groups,
manage-users` on `realm-management`, performs every operation a user-management console needs:

```
list users (paged) 200   count 200   search 200   create 201   update 204
disable 204   enable 204   reset-password 204   required-actions 204
list realm roles 200   assign role 204   read mappings 200   remove role 204
list sessions 200   force logout 204   delete 204
```

Negative control proves the grant is scoped rather than `realm-admin`:
`POST /clients -> 403`. (`GET /realms/appdev -> 200` is expected; we granted `view-realm`.)

Consequence: **Keycloak is the identity system of record.** Our Postgres holds application data
keyed by the Keycloak user id (`sub`), never a copy of users, credentials, or roles. No mirror, no
sync job, no two-writers problem. This is the single most consequential decision in the project and
it is now settled by measurement rather than preference.

Sub-finding: `PUT /users/{id}` with a partial body is a genuine **merge** — sending
`{"lastName":"OnlyThisField"}` left username/email/firstName/enabled/emailVerified intact. The edit
form can submit only changed fields; no read-modify-write cycle needed.

API trap worth keeping: `postLogoutRedirectUris` is **not** a field on `ClientRepresentation`
(400 "Unrecognized field"). It exists only as the attribute `post.logout.redirect.uris`.
