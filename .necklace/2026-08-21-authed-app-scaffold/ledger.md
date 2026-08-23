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

### The htmx / OIDC seam: three independent walls

Probed against the live authorize endpoint. An htmx XHR that receives a 302 to Keycloak cannot
produce a usable login, for three separate reasons, any one of which is sufficient:

1. **No CORS.** Neither `GET` nor the `OPTIONS` preflight returns any `Access-Control-Allow-*`
   header. Cross-origin XHR from the app origin cannot read the response at all. htmx fires a
   network error, swaps nothing. The user clicks and *nothing happens*.
2. **No framing.** `X-Frame-Options: SAMEORIGIN` and CSP `frame-ancestors 'self'`. The
   "login in a modal iframe" fallback is independently dead.
3. **Cookie flags.** Login cookies are `Secure; SameSite=None` over plain HTTP. This works only
   because browsers treat `http://localhost` as a secure context. Binding the stack to a LAN IP
   instead of localhost breaks login with no obvious cause. Keep the template on localhost.

Token lifetimes make this the common case rather than an edge case: `expires_in: 300`,
`refresh_expires_in: 1800`. Five minutes idle on an open tab, then one click.

The escape hatch is `HX-Redirect` (litestar-htmx's `ClientRedirect`): a header telling htmx to do a
top-level browser navigation. It works because it stops being a cross-origin fetch. Consequence for
design: the unauthenticated response must *vary on whether the request came from htmx*, which means
it belongs in one shared layer, not in each handler.

### Role and audience claims are not where the obvious code looks

Default realm, no mappers, alice holding `app-admin`:

```
access_token:  realm_access.roles = ['default-roles-appdev','offline_access','app-admin','uma_authorization']
               aud = account      azp = webapp
id_token:      realm_access.roles = None          <-- absent entirely
               aud = webapp
```

Two traps in one. The ID token is what most examples decode for user info, and it has **no roles**.
And the access token's audience is `account`, so validating `aud == webapp` on it **fails**.

Fixed in the realm seed with two protocol mappers (`oidc-usermodel-realm-role-mapper` with
`id.token.claim: true`, and `oidc-audience-mapper` for `webapp`). Re-probed after import:

```
access_token:  realm_access.roles = ['app-admin']   aud = webapp
id_token:      realm_access.roles = ['app-admin']   aud = webapp
```

Non-admin bob, same flow: `['default-roles-appdev','offline_access','uma_authorization']` — no
`app-admin`. The gate has something real to test.

### Issuer pinning — solved, and worth understanding

Same realm, two hostnames, before pinning:

```
via localhost:18080  ->  iss: http://localhost:18080/realms/appdev
via keycloak:8080    ->  iss: http://keycloak:8080/realms/appdev
```

A token minted through the browser fails `iss` validation against discovery fetched internally.
This is the classic containerized-Keycloak breakage.

`KC_HOSTNAME=http://localhost:18080` plus `KC_HOSTNAME_BACKCHANNEL_DYNAMIC=true` decouples the two
cleanly. Discovery fetched from *inside* the network then reports:

```
issuer:        http://localhost:18080/realms/appdev   <-- pinned, matches browser-minted tokens
token_endpoint: http://keycloak:8080/realms/...       <-- still the reachable internal route
```

One stable issuer identity for validation; correct per-network routing for backchannel calls.
Exactly what is needed, and it is a config decision rather than application code.

### Bootstrap mechanics

- **Named volume is mandatory.** Learned by losing the realm: recreating the containers wiped
  Postgres because data sat in the container's ephemeral layer. Also the reason the spec names
  "restart preserves" and "reset discards" as two distinct operator outcomes.
- **Hand-authored realm seed beats an export.** A Keycloak full export is thousands of lines of
  UUIDs and defaults and is unreadable in review. `repl/realm/appdev-realm.json` is ~90 lines and
  says only what we mean: one realm, one role, one client with two mappers, two humans, one service
  account with a scoped grant. Verified to import cleanly from cold.
- **`--import-realm` is skipped once the realm exists.** Log, verbatim:
  `Strategy: IGNORE_EXISTING` / `Realm 'appdev' already exists. Import skipped`. Directly verified:
  added a user to the seed, restarted, user did not appear. The seed is a baseline, not a
  declarative desired state. Do not build a workflow that assumes editing it takes effect.
- **Timings.** Cold (empty volume, with import) **22.0s**. Warm (volume intact) **5.6s**. Import
  adds nothing measurable.
- **Healthcheck.** KC 26 minimal image has `bash` but no curl/wget/nc, so `/dev/tcp` is the only
  probe available. Two failures on the way to a working one, both worth remembering:
  bare `\n` in the request gets `HTTP/1.0 400` (HTTP wants CRLF); and nested escaped quotes
  (`grep -q '"status": "UP"'`) get mangled through the YAML + CMD-SHELL layers and silently never
  match. Exec form plus a quote-free pattern works: `["CMD","bash","-c", ... grep -q UP <&3]`.
  Healthy in ~14s. **Note:** my first diagnosis of this blamed `/bin/sh` not being bash — that was
  wrong, `/bin/sh` is a symlink to bash in this image. The cause was the quoting.

### ORM constraint (user, mid-session)

SQLAlchemy + Alembic are a given. **No navigation properties.** Following a foreign key is always
explicit opt-in; the ORM is a typed DSL over literal rows, not an object graph. Rationale given:
prevents N+1 from arising invisibly.

Two ways to honour this and the spec deliberately does not choose between them (CUJ-level call):
declare no `relationship()` at all and write explicit joins, or declare them with `lazy="raise"` so
that any unplanned traversal raises instead of quietly issuing a query. The second keeps the typed
navigation available at the call site while making the cost impossible to pay by accident, and it
lines up with the standing "fail fast over fail silently" rule. Leaning that way, not deciding here.

### Process notes

- `pkill -f '<pattern>'` where the pattern appears in the invoking command line kills the invoking
  shell. Did this twice (`sleep 1200`, then `podman-compose -f compose-probe`), losing a file write
  the first time. Kill by recorded PID instead.
- Probe stack torn down and verified clean: no containers, volumes, networks, or listening ports on
  18080/19000/15432. Host memory back to 17 GiB used / 74 free, matching session start.

### Rejected

- **Mirroring users into Postgres.** No operation the admin console needs is unavailable over the
  Admin REST API under a scoped service account, so a mirror buys nothing and costs a two-writer
  sync problem. Settled by the CRUD probe rather than by preference.
- **Linking to the Keycloak admin console instead of building an admin plane.** The user asked for a
  user-management console in the app. Also the Keycloak console is a master-realm-shaped experience
  and exposes far more than user management.
- **An iframe/modal login.** Blocked by `X-Frame-Options` and CSP independently of CORS.
- **Hand-rolling service ordering with entrypoint wait loops.** Unnecessary: podman-compose 1.6.0
  honours `depends_on: condition: service_healthy`, measured with zero connection errors in the
  Keycloak log.
- **A full Keycloak realm export as the seed.** Unreadable in review; see above.

### Correction: three fake open questions, now decided

All three "open questions" in the first draft of `spec.md` were answerable from constraints already
on the table. Removed; the section is gone. What was wrong and what they resolve to:

**Session storage.** Presented as a three-way trade-off between a signed cookie, a Postgres-backed
store, and Redis. It was never three-way. SQLAlchemy and Alembic are a stated given, Postgres is
already in the stack, and the two alternatives each violate something already decided: Redis adds a
container to a stack whose whole point is minimalism, and the cookie puts refresh tokens in the
browser. **Decision: session state lives in the app's own Postgres, through the same ORM layer as
application data.** Litestar ships no Postgres store, so we write one — bounded work, and the only
option that adds neither a container nor a browser-held credential.

**Seeded users.** **Decision: seed enough users to exercise search and paging.** The actor-outcome
table already promises search and paging in the admin plane; two rows cannot demonstrate either, and
the tests that close those outcomes need something to page through. The outcomes decided this.

**Seed-drift warning.** **Decision: warn.** The standing rule is fail fast over fail silently, and
the inert-seed behaviour is a documented trap (`IGNORE_EXISTING`, import skipped) that costs a
confusing half-hour when silent. Folded into the existing fail-loudly paragraph rather than added as
a new idea.

Root cause worth keeping: I generated optionality that the constraints had already collapsed, then
asked for a decision on it. necklace-spec names this exact trap — "a well-worded question reads like
progress, which is the trap. Check its shape, not how it feels." The shape test is whether the
constraints already listed in the same document force an answer. For all three, they did. A question
survives only if two answers remain defensible *after* every stated constraint is applied.

### Correction: Podman is not a constraint

The session-opening entry above called Podman "**No Docker**" and flagged podman-compose as "a live
risk for the one-press claim." Both framings are wrong and the correction matters beyond this
project, so it is recorded here and in persistent memory rather than only patched in `spec.md`.

Wrong on the facts, verified on this machine and against Podman's own tooling:

- **Podman serves a Docker-compatible API socket.** `/run/user/1000/podman/podman.sock` already
  exists; `podman.socket` is a ready systemd user unit, merely not enabled. So "there is no docker
  socket" was false.
- **Real Compose v2 is the preferred provider.** `podman compose --help`, verbatim: "The default
  compose providers are docker-compose and podman-compose. If installed, **docker-compose takes
  precedence** since it is the original implementation of the Compose specification," and it "sets
  up the environment in a way to let the compose provider communicate transparently with the local
  Podman socket." Using podman-compose here is a consequence of what happens to be installed, not a
  platform limit. "Compose v2 Go behaviour is unavailable" was false.
- **Images are OCI.** crun 1.21, netavark, cgroups v2, overlay, OCI spec 1.0.0. Anything built here
  runs under any OCI runtime.
- **The privileged-port claim was misattributed.** `net.ipv4.ip_unprivileged_port_start = 1024` is a
  *rootless* property — Docker's rootless mode has the identical restriction and root Docker does
  not. It is not a Podman property, and it is tunable. The template binds 8000/5432/18080 anyway,
  so it never applied.

And the probes had already said so. Health-gated ordering, named volumes, and healthchecks were all
measured working *before* I wrote the constraint bullet claiming a divergence risk. The data
contradicted the framing and the framing won anyway.

Root cause: training-corpus bias. Docker is over-represented as the default, so Podman gets written
up as the substitute-with-caveats even when direct measurement shows parity. This is precisely the
frequency-as-negative-evidence trap in the standing instructions, and it is worth noticing that it
survived contact with my own contradicting measurements — which is what makes it a bias rather than
an error.

Podman's actual advantages over Docker, since the comparison was raised: daemonless (containers are
direct children of the user, no privileged long-running daemon), rootless by default, and native
systemd integration through Quadlet, where a container is a first-class unit with real dependency
management, boot integration and auto-update. Default runtime on Fedora, RHEL and CentOS.

Rule going forward: where a machine has Podman, that is the container runtime. It does not appear
under Constraints as a limitation, and compose compatibility is not hedged. If a probe shows a
feature works, the write-up says it works — not that it works despite something.

## Stage 2 — CUJ research

Twelve actor-outcome pairs, not thirteen as I said when handing over stage 1. Miscount, no
consequence; the table was always twelve.

### The shared auth layer works, and the assertion is sharp

`repl/htmx_auth_probe.py` builds a real Litestar app with one middleware and drives it through
`create_test_client(request_class=HTMXRequest)`:

```
browser navigation, no session :  302   Location=/auth/login?next=%2Fdashboard   HX-Redirect=None
htmx request,       no session :  200   Location=None                           HX-Redirect=/auth/login?next=%2Fdashboard
authenticated                  :  200   body='<p>hello</p>'
```

One layer, behaviour varying on the `HX-Request` header. The spec's central approach claim is
therefore demonstrated rather than asserted.

`ClientRedirect`'s source explains why the assertion is worth writing exactly this way:

```python
def __init__(self, redirect_to: str) -> None:
    """Set status code to 200 (required by HTMX), and pass redirect url."""
    super().__init__(content=None, headers=get_headers(...redirect=redirect_to))
    del self.headers["Location"]
```

Status **200**, `HX-Redirect` set, `Location` **deleted**. htmx ignores a 302 body-swap into a
fragment and requires the 200 + header form to perform a top-level navigation. So the test asserts
all three facts — status is 200, `HX-Redirect` is present, `Location` is absent — because a naive
implementation returns 302 + `Location` and produces exactly the silent dead click.

### A Postgres session store is a six-method contract

`litestar.stores.base.Store` abstract methods, so the scope of "we write one" is known and small:

```
get(key, renew_for=None) -> bytes | None
set(key, value, expires_in=None) -> None
delete(key) -> None
delete_all() -> None
exists(key) -> bool
expires_in(key) -> int | None
```

Renewal-on-read (`renew_for`) and TTL introspection (`expires_in`) are part of the contract, so the
store's tests need an expiry case, not only round-trip.

### Test harness and naming

Greenfield: no existing tests, so no convention to match. Adopting pytest defaults — `tests/test_*.py`,
snake_case function names stating condition and expectation. Integration tests drive the real stack;
`create_test_client` covers the app-only cases.

## Stage 3 — implementation notes

### CUJ-02: the test harness could not log in, and the reason is worth keeping

The auth-code flow worked under curl during stage 1 but returned **400** from the pytest helper.
Cause, found by logging the outgoing request rather than guessing: httpx sent **no `Cookie` header
at all**.

Keycloak marks `AUTH_SESSION_ID`, `KC_AUTH_SESSION_HASH` and `KC_RESTART` as `Secure; SameSite=None`
(noted in stage 1). Browsers send `Secure` cookies to `http://localhost` because localhost counts as
a trustworthy origin. Python's `http.cookiejar`, which httpx uses, applies the plain RFC rule and
refuses to send them over plain HTTP. So the login POST arrived with no session context and Keycloak
answered 400.

This is a **test-harness** problem, not an application one — real browsers are unaffected. The
helper now builds the `Cookie` header by hand from the jar. Two wrong guesses preceded the fix
(cookie *merging*, then the form action), both discarded once the request log showed the header was
simply absent. Worth remembering as the general lesson: log what was actually sent before theorising
about why the far end rejected it.

Second, smaller: the login page carries more than one `action=`, so the helper now targets
`id="kc-form-login"` specifically rather than taking the first match.

### CUJ-02: seed grown to 16 humans

Two accounts cannot demonstrate paging, which the CUJ requires. The seed now carries alice (admin),
bob (plain) and fourteen more, plus the service account.

### CUJ-03: the two regression tests are not vacuous, and here is the proof

Both the issuer and audience tests passed the moment they were written, because CUJ-01
and CUJ-02 had already put the fixes in place. A test that passes on creation is testing
nothing until shown otherwise, so both fixes were removed and the stack rebuilt:

```
FAILED test_issuer_is_pinned_across_browser_and_internal_hostnames
FAILED test_access_token_audience_is_the_app_client_not_account
2 failed, 4 deselected
```

Restored, both pass again. They are genuine regression guards.

One nuance the break revealed: with the audience mapper removed the access token has **no
`aud` claim at all**, rather than `aud: account` as measured in stage 1. The difference is
the default `account` roles, which the hand-authored seed does not grant and a
console-created realm does. The assertion now handles both shapes rather than dying with
a `KeyError`.

### CUJ-03: migrations cannot run inside application startup

`create_app()` called `alembic upgrade head`, and Alembic's `env.py` drives its own loop
via `asyncio.run()`. Under Litestar the loop is already running:

```
RuntimeError: asyncio.run() cannot be called from a running event loop
```

Rather than work around it — a sync driver purely for migrations, or nest_asyncio — the
migration step moved to a container entrypoint that runs before the server process
starts. Separate process, no loop conflict, and a failed migration stops the container
instead of leaving a server running against the wrong schema. The image also had to carry
`migrations/` and `alembic.ini`, which it did not; a stale image was serving old routes
and masking the problem.

### CUJ-03: asyncpg binds connections to the loop that opened them

The refresh test called `asyncio.run()` three times against a cached module-level engine
and died with `Event loop is closed` during teardown. Fixed by making it one async test
in one loop, plus a `fresh_db` fixture that resets and disposes the engine around tests
that touch the database directly.

### Deviation from the CUJ document: a typed session table, not Litestar's `Store`

Stage 2 recorded the six-method `Store` contract as the shape of "we write a Postgres
store". The implementation does not use it. `Store` is byte-oriented (`get -> bytes`),
and session state here is structured: subject, username, roles, three tokens, and an
expiry that wants to be a real timestamp column. Forcing that through an opaque blob
would have made the expiry unqueryable and the refresh logic harder to read for no gain.

`app_session` is therefore a typed table with an Alembic migration. Litestar's session
middleware is not used at all; the auth layer reads the cookie itself. Recorded here
because the CUJ document implied otherwise.

### Process deviation: tests written after code for CUJ-04..10

CUJ-01, CUJ-02 and CUJ-03 followed the intended order — tests first, watched red, then
implemented. CUJ-04 through CUJ-07 did not: implementing CUJ-03's shared layer required
building the sign-in routes, the greeting page and the htmx fragment, so by the time
their tests were written the code already existed and they passed on the first run. The
same happened for CUJ-08 and CUJ-10, whose controller was written while a stack rebuild
was in flight.

Recorded rather than glossed, because "passed first time" is exactly what an untested
test looks like. Every test that passed on creation was therefore checked by breaking the
thing it claims to protect:

| Broken | Result |
| --- | --- |
| audience mapper and `KC_HOSTNAME` removed | both CUJ-03 regressions fail |
| htmx branch of the unauthenticated response removed | 2 CUJ-06 tests fail |
| `require_admin` gate disabled | 12 of 15 CUJ-10 tests fail |

CUJ-09 needed no such check: it found a real bug on first run (below).

The honest lesson is that CUJ-03 was too large a slice. It was named the keystone in
stage 2, and being the keystone is exactly why implementing it dragged four other slices'
code along with it. A finer cut — the guard and token validation separately from the
routes that use them — would have kept the order intact.

### CUJ-09: decorated controller methods are not callable as methods

The admin mutations each ended with `return self.users_table(request)`, reusing the
sibling handler to re-render the table. Every mutation returned **500** while the
underlying Keycloak calls logged `201 Created` — the provider was doing its job and the
handler was failing afterwards.

Litestar turns a decorated controller method into a route-handler object, so
`self.users_table(...)` is not an ordinary method call. Fixed by extracting a plain
`_table(request, query, page)` function that both the route and every mutation call.
Found by the tests, not by reading.

### CUJ-12: two design problems the tests exposed

1. **`app = create_app()` at module scope.** Importing anything from `app.main` built the
   whole application, so a test that wanted one helper paid for full construction and
   died with `SystemExit` when configuration was absent. Now `app_factory()`, which the
   Litestar CLI accepts directly.
2. **`sync_to_thread=True` on two async handlers**, which does nothing and warns. Removed.

Also: `state` is a reserved handler kwarg in Litestar. A path parameter named `state`
(`/users/{user_id}/enabled/{state}`) is rejected at startup with
`ImproperlyConfiguredException`. Split into `/enable` and `/disable`, which reads better.

### Seed-drift warning: how it is implemented

`scripts/seed-drift.sh` hashes `deploy/realm/*.json` and records it under `.stack-state/`
after a successful `make up`; a later `make up` compares and warns, naming `make reset`.
`make reset` forgets the hash. Host-side state rather than anything in the volume, which
keeps it simple and transparent; the worst failure mode is a spurious warning after
someone deletes the file.

### CUJ-11: the warm-restart number from stage 1 did not survive the real stack

Stage 1 measured a warm restart at **5.6s** and the CUJ document turned that into
`test_warm_restart_is_materially_faster_than_a_cold_one` with a `< 20s` threshold. It
failed at **31.3s**, and chasing it produced the most useful sequence of the whole build.

What the 5.6s figure actually measured: two services (no app, no build context),
`podman-compose stop` then `up -d`. Not comparable to the shipped stack.

Three attempts, each disproved by measurement rather than reasoning:

1. **Blamed `--build` in `make up`.** Removed it — `up` now builds only when the image is
   missing, which is right anyway since source is bind-mounted and the server reloads.
   Still **25.4s**. Not the cause.
2. **Tried `compose stop` + `compose start`.** The app came back **unhealthy**:
   `cannot reach the identity provider ... Connection refused`. `podman compose start`
   launches every service at once and **ignores `depends_on` health conditions**, unlike
   `up`. Worth knowing, and a nice incidental proof that CUJ-12's fail-loudly startup
   check does its job — it caught a real ordering bug rather than serving a broken site.
3. **Tried `compose stop` + `compose up`.** **33.8s**, and the containers came back with a
   fresh uptime: podman-compose *recreates* on `up` rather than restarting stopped
   containers. There is no cheap reuse path through compose at all.

Doing the ordering by hand (`podman start` per service, waiting for health between)
reached **21.1s**. Better, and still dominated by Keycloak: a JVM service takes most of
ten seconds to come back however it is started. That floor is not going anywhere.

**The question was wrong.** The dev loop does not restart Keycloak. `src/` is bind-mounted
and the server reloads, so editing Python costs nothing at all. What is worth making fast
is restarting *the app*: **9.5s**, with Postgres and Keycloak untouched.

So `make restart` now recycles the app container alone, and the timing test — which I
invented in stage 2, and which CUJ-11's actual outcome (persistence, not speed) never
asked for — is replaced by two tests that assert something true and worth protecting:

- `test_a_signed_in_session_survives_an_app_restart` — the payoff for keeping sessions in
  Postgres instead of process memory, and a test that would fail the moment someone
  "simplified" them into an in-memory dict.
- `test_restarting_the_app_leaves_the_provider_and_database_running` — the dev loop stays
  cheap.

The README's "warm restart is about 6" was wrong and is corrected to the measured numbers.

## Stage 3 complete

Full suite: **63 passed in 2:40**, driving the real stack throughout — signing in through
Keycloak, exercising the Admin REST API, restarting containers, and cold-resetting the
volume. The CUJ document named 49 tests; the extra 14 are parametrisation (one per admin
action) and control tests added where a negative assertion needed a positive twin.

Twelve CUJ beads closed. One follow-up left open: `htmx-litestar-pg-keycloak-gdq`, a
provider refusal surfacing as a bare 500 in the admin plane, out of scope for CUJ-09.

Stack torn down and verified: no containers, no networks, nothing listening on 8000,
18080, 19000 or 15432. The named volume is deliberately kept — `down` preserves data and
`reset` discards it, which is the operator distinction CUJ-11 exists to protect.

### What the build changed about the plan

Four things the spec and CUJ document did not anticipate, all recorded above in detail:

- migrations cannot run inside application startup (Alembic drives its own event loop);
- a typed session table replaced the `Store` contract stage 2 had assumed;
- `podman compose start` ignores `depends_on` health gating while `up` honours it, and
  `up` after `stop` recreates rather than reuses — so there is no cheap full-stack
  restart, and the dev loop restarts the app alone;
- stage 1's 5.6s warm-restart figure did not survive the real three-service stack, and
  the timing test built on it was replaced with tests of behaviour rather than speed.

### Honest note on ordering

CUJ-01, 02 and 03 were test-first. CUJ-04 through 10 were not, because implementing the
keystone dragged their code along with it. Every test that passed on creation was
therefore verified by breaking what it protects; the three break-and-restore cycles are
recorded above. The structural lesson — CUJ-03 was too coarse a slice — is the thing worth
carrying into the next run of this pipeline.
