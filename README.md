# htmx-litestar-pg-keycloak

Template repo to kickstart the way I want to write local python web apps: litestar, HTMX, postgres, keycloak. All containerized so it just runs with user auth from the start with one button press.

## Run it

```sh
make up       # start, and wait until a login is actually servable
make restart  # restart the app alone -- the dev loop
make down     # stop, keep data
make reset    # stop and discard all data, back to the seeded baseline
```

Then open http://localhost:8000 and sign in.

| account | password | role |
| --- | --- | --- |
| `alice` | `devpassword` | admin — sees the Users area |
| `bob` | `devpassword` | plain user |

Fourteen more seeded users exist so search and paging have something to work with.
Keycloak's own console is at http://localhost:18080 (`admin` / `devpassword`).

`make up` blocks until every service reports healthy, rather than returning the moment
compose does. Measured on a 32-core machine: a cold `make up` takes about 25 seconds and
a second one about the same, because `make down` removes the containers and Keycloak
re-derives its configuration on every start. Most of that is the JVM, and it is not worth
optimising.

You rarely pay it. `src/` is bind-mounted and the server reloads itself, so editing Python
costs nothing. `make restart` recycles the app container alone in about 9 seconds, leaving
Postgres and Keycloak up; use it after a dependency or environment change. Your session
survives it, because sessions live in Postgres rather than in the app process.

## What you get

A signed-in page that greets you by name, and an admin area with full user
management — create, edit, enable/disable, reset password, grant and revoke the
admin role, force sign-out, delete — with search and paging.

**Keycloak is the system of record for users.** There is no local user table and no
sync job. The admin area is a thin front end over Keycloak's Admin REST API, driven
by the application client's own service account under a scoped grant. Application
data is keyed by the Keycloak user id (`sub`).

## Adding a page

Everything is protected by default. Write a handler; it requires a session:

```python
@get("/reports")
async def reports(request: Request) -> Template:
    who = current_session(request)          # username, roles, subject
    return Template("reports.html.j2", context={"who": who})
```

Opt out with `@get("/pricing", opt={"public": True})`. Role-gate a controller with
`guards = [require_admin]`. Redirects, token refresh, and role reading all come from
the shared layer in `src/app/auth.py` — you do not reimplement them per route.

## Four things this template already gets right

These are the ways the obvious assembly of these four parts is broken. Each has a test
that fails if someone undoes the fix.

**htmx requests do not die silently.** When a session expires and you click an
htmx-driven control, the app answers `200` with `HX-Redirect`, not a `302`. Keycloak
sends no CORS headers, so an XHR that follows a `302` cross-origin is blocked, htmx
swaps nothing, and the click does nothing at all — no error, no navigation. Framing the
login page instead is blocked independently by `X-Frame-Options` and CSP. With a
five-minute access token against a thirty-minute session, this is the normal path for
anyone with a tab open, not an edge case.

**The issuer is pinned.** Keycloak derives the issuer from the hostname it was reached
by, so a browser-minted token (`localhost:18080`) and discovery fetched inside the pod
(`keycloak:8080`) disagree, and validation fails. `KC_HOSTNAME` plus
`KC_HOSTNAME_BACKCHANNEL_DYNAMIC` pins the identity while keeping internal routing.

**Roles are in both tokens.** By default realm roles appear in the access token and are
absent from the ID token — the one most examples decode for user info — so a role gate
written the obvious way silently admits nobody. The realm seed adds a mapper.

**The audience is the client.** Keycloak's default access-token audience is `account`,
so checking `aud == client_id` rejects every real token. The seed adds an audience
mapper.

## Layout

```
compose.yml              postgres + keycloak + app, health-gated ordering
deploy/realm/            the realm seed: role, client, mappers, users
deploy/initdb/           creates keycloak's database beside the app's
src/app/auth.py          the shared auth layer (guards, htmx-aware redirects)
src/app/oidc.py          OIDC relying party -- Litestar ships none
src/app/kcadmin.py       Keycloak Admin API client for the admin plane
src/app/sessions.py      server-side sessions; tokens never reach the browser
src/app/models.py        tables, with no navigation properties by design
migrations/              alembic; applied by the container entrypoint
tests/                   integration tests that drive the real stack
```

## Conventions worth keeping

**The ORM describes rows, not an object graph.** There are no `relationship()`
declarations. Following a foreign key is an explicit join written at the call site, so
an N+1 pattern cannot appear invisibly.

**The realm seed is a seed, not desired state.** Keycloak skips the import once the
realm exists, so editing `deploy/realm/` has no effect on a running volume. `make up`
warns when the seed has changed since it was imported and names `make reset`.

**Nothing here is a real secret.** The client secret and passwords are development
values, obvious on sight, and a template gets copied by definition.

## Tests

```sh
make setup   # local venv
make up
make test
```

Integration tests drive the real stack: they sign in through Keycloak, exercise the
admin API, and restart the containers. They are slow and they are the point.

## Requirements

Podman (rootless is fine) and GNU make. Compose runs through `podman compose`, which
uses `docker-compose` when it is installed and `podman-compose` otherwise; the stack
does not depend on quirks of either.
