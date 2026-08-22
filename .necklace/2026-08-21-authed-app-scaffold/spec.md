# Authenticated app scaffold: Litestar + HTMX + Postgres + Keycloak

No ticket. Greenfield, from `README.md`.

## The problem

Every local web app toy project restarts identity from zero, and the honest options are all bad:
hand-rolled password tables, or no auth until "later" (which never arrives, and by then the app has
grown a shape that assumes no user identity). The intent here is a template that already has real
user authentication working before a line of app code is written, so the shape is right from commit
one.

The reason this needs a design rather than a weekend of wiring is that the naive assembly of these
four parts is broken in four specific, measured ways. All four were confirmed by running the real
stack (`repl/`), not by reading documentation:

- **Litestar ships no OIDC relying party.** Grepping the installed 2.24.0 package for
  `oidc|openid|well-known|authorization_code|token_endpoint` returns 8 hits, all inside
  `litestar/openapi/` — OpenAPI metadata describing OAuth flows, not an implementation. Discovery,
  code exchange, JWKS verification, refresh, and logout are all ours. Its JWT helper additionally
  fails to import at all without a JWT library that the standard extra does not install.
- **An htmx request that hits an expired session fails silently.** Keycloak's authorize endpoint
  returns no CORS headers on either the GET or the preflight, so a cross-origin XHR cannot read the
  response: htmx swaps nothing and the user clicks a dead button. The obvious fallback is blocked
  independently — the same endpoint sends `X-Frame-Options: SAMEORIGIN` and CSP
  `frame-ancestors 'self'`, so the login form cannot be framed either. With an access-token lifespan
  of 300s against a 1800s session, this is the *normal* path for anyone who leaves a tab open, not
  an edge case.
- **The role claim is not where the obvious code looks for it.** By default the realm role lands in
  the access token's `realm_access.roles` and is entirely **absent** from the ID token — which is
  the token most examples decode for user information. An admin gate written the obvious way sees no
  roles and silently never grants. The same default also sets the access token's audience to
  `account` rather than the client, so audience validation written the obvious way fails.
- **The token issuer changes with the hostname used to reach Keycloak.** Reached at `localhost` it
  issues one issuer; reached at the in-network service name it issues another. A token minted
  through the browser therefore fails validation against discovery fetched from inside the network.

A template that does not solve these four hands the next project a subtly broken auth layer, which
is worse than no auth layer, because it looks finished.

## Actors

- Developer adopting the template (clones it, runs it, then builds their own app on it)
- End user (signs in, sees an authenticated page)
- Admin user (an end user holding the admin role)
- Operator (the same developer, running and resetting the stack day to day)

## Actor-outcome pairs

| Actor | Must be able to observe |
| --- | --- |
| Developer adopting the template | From a fresh clone, one documented command brings the whole stack up with working authentication and no manual console steps; a second documented command tears it down and leaves nothing running |
| Developer adopting the template | The seeded accounts and the admin role exist on first boot without anyone clicking through the Keycloak console |
| Developer adopting the template | Adding a new protected page requires marking it protected, and nothing else; the redirect, refresh, and role behaviour come from shared machinery rather than being re-implemented per route |
| End user | Visiting the app while signed out lands on the identity provider's login page, and after signing in lands back on the page originally requested, signed in |
| End user | A page that says hello and identifies them by name confirms the session is real |
| End user | Clicking an htmx-driven control after the access token has expired continues to work, without a visible error and without a dead click; if the whole session has expired, they get a real login page rather than silence |
| End user | Signing out ends the session at the identity provider, not only in the app: returning to a protected page requires signing in again |
| Admin user | An admin area is reachable and lists the realm's users with search and paging |
| Admin user | They can create a user, edit a user's details, enable and disable a user, trigger a password reset, grant and revoke the admin role, force a sign-out, and delete a user — and see each change reflected immediately |
| End user (non-admin) | The admin area is not reachable: it is absent from their navigation, and requesting its address directly is refused rather than merely hidden |
| Operator | Restarting the stack preserves users created through the admin area; a distinct documented command discards all state and returns to the seeded baseline |
| Operator | When the app cannot reach the identity provider or the database, it fails loudly at startup rather than serving a degraded site |

## Constraints

- **Podman, rootless, no Docker.** The target machine has podman 5.7.0 and `podman-compose` 1.6.0 as
  the compose provider; there is no docker binary and no docker socket. Anything depending on Compose
  v2 Go behaviour, a docker socket, or privileged ports is unavailable. Verified working under this
  provider: service ordering gated on health conditions, named volumes, and container healthchecks.
- **Cold start is 22s; warm restart is 5.6s.** Measured, rootless, against an empty volume: about 6s
  of that is the identity server re-deriving its configuration on every dev-mode boot and about 5s is
  first-run schema creation. "One button press" must therefore mean one command that blocks until the
  stack is genuinely ready, not one command that returns immediately and leaves the developer
  guessing. Both numbers are acceptable; neither is worth optimising before the template works.
- **The identity provider is the system of record for users, credentials, and roles.** Confirmed by
  measurement: a confidential client's service account, granted only user-and-realm *read* plus
  user *manage* permissions, performs every operation the admin area needs — list, count, search,
  create, update, enable, disable, reset password, set required actions, read and assign and revoke
  realm roles, list sessions, force logout, delete. A negative control confirms the grant is scoped
  rather than administrative: creating a client is refused. There is consequently no justification
  for copying users into our database, and doing so would create a two-writer problem for no gain.
- **Application data is keyed by the identity provider's user identifier and holds no copy of user
  identity.** Follows from the constraint above.
- **The ORM is used as a typed description of literal rows, with no navigation properties.**
  Following a foreign key is always explicit opt-in, so that an N+1 query pattern cannot arise
  invisibly; an accidental implicit load must fail loudly rather than quietly issuing queries.
- **The realm seed is a seed, not a source of truth.** The import is skipped outright once the realm
  exists — observed directly in the server log as `Strategy: IGNORE_EXISTING` followed by
  `Realm 'appdev' already exists. Import skipped`, with an edited seed file having no effect on a
  running volume. Picking up a changed seed requires discarding state, which is why the operator
  outcomes above name two distinct commands.
- **Secrets in the committed template are development-only and must be obviously so**, because a
  template is copied by definition and a plausible-looking secret will be copied with it.

## Approach

The app is a **confidential OIDC client** performing the authorization-code flow server-side. Tokens
live only on the server; the browser holds nothing but an opaque session reference. This is what
makes the htmx problem tractable, and it keeps refresh tokens out of the browser.

**A single shared authentication layer owns every protected route**, rather than each handler
arranging its own. That layer carries the four corrections above: it validates against a pinned
issuer identity while reaching the provider over the internal network route; it reads roles from
whichever token actually carries them, with the realm seed configured so that both tokens do and the
audience names our client; it refreshes an expired access token transparently mid-request; and it
answers unauthenticated requests differently depending on who asked. A normal browser navigation gets
an ordinary redirect. An htmx request gets a response that instructs htmx to perform a full top-level
navigation instead of a fragment swap — the one mechanism that escapes both the CORS wall and the
framing wall, because it stops being a cross-origin fetch and becomes a browser navigation.

**The admin area is a thin, role-gated front end over the provider's user-management API**, driven by
the client's own service account under a least-privilege grant. It is not a second copy of user
state, and it is not a link to the provider's console. Authorization is enforced server-side on every
admin request; hiding the navigation entry is presentation, not protection.

**The stack is one command up and one command down**, with a third that discards state. One database
server hosts two logically separate databases so the app and the provider never share a schema. Every
service declares a health condition and dependants wait on it, so the single command returns only
when the stack can actually serve a login. Application state persists across restarts; discarding it
is a deliberate, separately-named act.

**The app fails loudly.** Missing configuration or an unreachable dependency aborts startup rather
than degrading into a site that serves pages but cannot authenticate.

## Open questions

| Question | Why it cannot be settled by reading or running |
| --- | --- |
| Should the server-side session live in a signed cookie, or in a store backed by the Postgres we already run? Litestar ships file, memory, redis and valkey stores but **no Postgres store**, so the database-backed option means writing one; the cookie option needs no new infrastructure but puts refresh tokens in the browser, and a redis container cuts against the minimal-stack goal. | The three options all work. Choosing between them is a risk-appetite and infrastructure-minimalism trade-off for a local dev template, not a fact about the system. |
| Should the seeded baseline include a handful of throwaway users, or only the two role-distinct accounts needed to demonstrate the admin gate? | Depends on whether you want the user list to look realistic when exercising search and paging, which is a preference about the development experience. |
| Should `make up` on an existing volume warn when the realm seed has changed since import, or stay silent? | A warning costs a startup check and some noise; silence costs an occasional confusing half-hour. Which is worse is a judgment about your own tolerance. |
