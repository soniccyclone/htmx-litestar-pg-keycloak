# CUJ document: Authenticated app scaffold

Derived from `spec.md` in this directory. One CUJ per actor-outcome pair; twelve pairs, twelve CUJs.

Tests are pytest. `tests/test_*.py`, snake_case names stating condition and expectation. Tests that
need the real identity provider and database are marked `integration` and run against the compose
stack; the rest use Litestar's `create_test_client`.

---

## CUJ-01: Developer brings the whole stack up with one command and tears it down with another

**Actor:** developer adopting the template
**Trigger:** fresh clone, nothing running, no images warm
**Journey:**
1. Developer runs the documented up command.
2. System starts the database, creates the two logical databases, and starts the identity provider.
3. System waits until every service reports healthy, then reports the app's address.
4. Developer runs the documented down command.
5. System stops every container and leaves no container, network, or listening port behind.

**Tests to create:**

| Test | Input | Assertion | Informed by |
| --- | --- | --- | --- |
| `test_up_returns_only_when_login_page_is_actually_servable` | cold start, no volume, no warm images | the up command's exit is followed immediately by a successful request to the provider's login page, with no polling by the test | REPL: cold start 22.0s, and `compose up` returns after 4.5s — returning is not readiness |
| `test_up_is_idempotent_when_already_running` | up command run twice in succession | second run exits zero and the stack is still serving | |
| `test_down_leaves_no_containers_networks_or_ports` | stack up, then down | no project container or network exists, and nothing listens on the app, database, or provider ports | |
| `test_app_service_waits_for_provider_health_not_just_start` | provider slowed so it starts late | the app container does not report ready before the provider is healthy, and its log contains no connection-refused lines | REPL: `depends_on: condition: service_healthy` verified working; zero retry lines in the provider log |

**Done when:** the tests above pass. All must be red when created.

**Beads:** `htmx-litestar-pg-keycloak-y3p`

---

## CUJ-02: Developer finds the realm, role, and accounts already there on first boot

**Actor:** developer adopting the template
**Trigger:** first boot against an empty volume
**Journey:**
1. Developer brings the stack up for the first time.
2. System imports the realm seed: the realm, the admin role, the application client, the seeded
   people, and the service account with its scoped grant.
3. Developer signs in as a seeded account without ever opening the provider's console.

**Tests to create:**

| Test | Input | Assertion | Informed by |
| --- | --- | --- | --- |
| `test_seeded_realm_exists_after_first_boot` | empty volume, one up | the realm's discovery document is served and names the expected issuer | |
| `test_seeded_admin_and_plain_accounts_can_both_sign_in` | the two role-distinct seeded accounts | both complete a full sign-in; the admin holds the admin role and the plain user does not | REPL: alice carries `app-admin`, bob does not |
| `test_service_account_grant_is_scoped_not_administrative` | the client's service account token | it can list users, and it is refused when it attempts to create a client | REPL: user CRUD all 2xx, `POST /clients` 403 |
| `test_seed_contains_enough_users_to_page` | the seeded realm, default page size | the user count exceeds one page, so paging has something to page | spec: search and paging outcomes need more than two rows |

**Done when:** the tests above pass. All must be red when created.

**Depends on:** CUJ-01

**Beads:** `htmx-litestar-pg-keycloak-ksc`

---

## CUJ-03: Developer protects a new page by marking it protected, and nothing else

**Actor:** developer adopting the template
**Trigger:** developer adds a page that should require sign-in
**Journey:**
1. Developer writes a handler and marks it protected.
2. System refuses it for anonymous callers, admits it for signed-in ones, refreshes an expired
   access token without the handler knowing, and validates tokens against a pinned issuer.
3. Developer writes no redirect, refresh, or claim-parsing code of their own.

This CUJ is the shared machinery. It is the seam every later CUJ leans on, which is why it carries
the two token-validation regressions.

**Tests to create:**

| Test | Input | Assertion | Informed by |
| --- | --- | --- | --- |
| `test_marking_a_handler_protected_is_sufficient` | a newly added handler with only the protection marker on it | anonymous request is refused and signed-in request succeeds, with no auth code in the handler | |
| `test_issuer_is_pinned_across_browser_and_internal_hostnames` | a token minted through the browser-facing hostname, validated by the app reaching the provider internally | validation succeeds, and the expected issuer is the browser-facing one | REPL: unpinned, the same realm issues `localhost:18080` and `keycloak:8080` issuers; a browser-minted token fails validation against internally-fetched discovery |
| `test_access_token_audience_is_the_app_client_not_account` | an access token from the seeded realm | its audience is the application client | REPL: default realm issues `aud: account`, so the obvious audience check fails |
| `test_expired_access_token_is_refreshed_without_the_handler_seeing_it` | a session whose access token has passed its lifetime but whose session is still live | the request succeeds, the handler is invoked once, and the stored access token afterwards differs from the one before | REPL: `expires_in` 300 against a 1800s session makes this the common path |
| `test_token_signed_by_an_unknown_key_is_rejected` | a well-formed token signed with a key absent from the provider's key set | the request is refused | |

**Done when:** the tests above pass. All must be red when created.

**Depends on:** CUJ-02

**Beads:** `htmx-litestar-pg-keycloak-18e`

---

## CUJ-04: Signed-out visitor signs in and lands back on the page they asked for

**Actor:** end user
**Trigger:** user opens a protected address while signed out
**Journey:**
1. User requests a protected page.
2. System sends them to the provider's login page, remembering where they were going.
3. User enters seeded credentials.
4. System exchanges the returned code for tokens, establishes a session, and returns the user to the
   page originally requested.

**Tests to create:**

| Test | Input | Assertion | Informed by |
| --- | --- | --- | --- |
| `test_anonymous_browser_request_redirects_to_provider_login` | plain browser navigation, no session | 302 whose target is the provider's authorization endpoint, carrying the app's client id | REPL probe: browser path yields 302 + `Location` |
| `test_sign_in_returns_user_to_originally_requested_page` | anonymous request to a deep protected page, then a completed sign-in | the final landing address is the deep page, not the site root | |
| `test_callback_rejects_a_mismatched_state` | a callback whose state does not match the one issued | the request is refused and no session is established | |
| `test_callback_rejects_a_replayed_code` | an authorization code already exchanged once | the second exchange is refused and no second session is established | |

**Done when:** the tests above pass. All must be red when created.

**Depends on:** CUJ-03

**Beads:** `htmx-litestar-pg-keycloak-jbh`

---

## CUJ-05: Signed-in user sees a page that greets them by name

**Actor:** end user
**Trigger:** user reaches the app's landing page while signed in
**Journey:**
1. User signs in.
2. System renders a page that greets them using their name from the session.

**Tests to create:**

| Test | Input | Assertion | Informed by |
| --- | --- | --- | --- |
| `test_landing_page_greets_the_signed_in_user_by_name` | a session for a seeded account with a known display name | the rendered page contains that name | |
| `test_landing_page_is_refused_when_signed_out` | no session | the request is refused rather than rendering a greeting for nobody | |

**Done when:** the tests above pass. All must be red when created.

**Depends on:** CUJ-04

**Beads:** `htmx-litestar-pg-keycloak-ki6`

---

## CUJ-06: htmx control keeps working after the access token has expired

**Actor:** end user
**Trigger:** user leaves a tab open past the access token lifetime, then clicks an htmx-driven control
**Journey:**
1. User loads a page and leaves it idle longer than the access token's lifetime.
2. User clicks a control that issues an htmx request.
3. System refreshes the access token behind the request and returns the fragment; the user sees the
   control work.
4. If the whole session has expired instead, the system answers in the form htmx acts on, and the
   browser navigates to a real login page rather than doing nothing.

This is the breakage that is invisible when wrong: the naive implementation returns a redirect the
browser silently cannot follow cross-origin, so the user clicks and nothing at all happens.

**Tests to create:**

| Test | Input | Assertion | Informed by |
| --- | --- | --- | --- |
| `test_htmx_request_with_expired_access_token_returns_the_fragment` | live session, access token past its lifetime, request carrying the htmx request header | 200 carrying the expected fragment, not a redirect of any kind | REPL: 300s access token against a 1800s session |
| `test_htmx_request_with_dead_session_returns_hx_redirect_not_a_302` | no session, request carrying the htmx request header | status is 200, an `HX-Redirect` header names the login address, and no `Location` header is present | REPL: `ClientRedirect` sets 200 and deletes `Location`; the provider sends no CORS headers, so a 302 leaves htmx unable to read the response and the click does nothing |
| `test_browser_navigation_with_dead_session_still_returns_a_302` | no session, request without the htmx header | 302 with a `Location`, and no `HX-Redirect` | REPL probe: the same layer must answer the two callers differently |
| `test_the_two_shapes_come_from_one_shared_layer` | two protected handlers, one added without touching auth code | both exhibit the htmx and browser behaviours above | |

**Done when:** the tests above pass. All must be red when created.

**Depends on:** CUJ-04

**Beads:** `htmx-litestar-pg-keycloak-b4g`

---

## CUJ-07: Signing out ends the session at the identity provider, not only in the app

**Actor:** end user
**Trigger:** user signs out
**Journey:**
1. User signs out in the app.
2. System discards the local session and sends the user through the provider's logout.
3. User returns to a protected page and is asked to sign in again rather than being admitted silently.

**Tests to create:**

| Test | Input | Assertion | Informed by |
| --- | --- | --- | --- |
| `test_sign_out_discards_the_local_session` | a live session, then sign-out | the session record no longer resolves and a protected page is refused | |
| `test_sign_out_ends_the_provider_session_too` | sign-out, then a fresh sign-in attempt | the provider presents its login page rather than silently re-issuing a session from a surviving provider cookie | |
| `test_sign_out_is_safe_when_already_signed_out` | sign-out with no session | it completes without error | |

**Done when:** the tests above pass. All must be red when created.

**Depends on:** CUJ-04

**Beads:** `htmx-litestar-pg-keycloak-tpb`

---

## CUJ-08: Admin opens the admin area and finds the realm's users, searchable and paged

**Actor:** admin user
**Trigger:** admin navigates to the admin area
**Journey:**
1. Admin signs in with an account holding the admin role.
2. Admin opens the admin area.
3. System lists the realm's users, a page at a time, with a search box.
4. Admin searches for part of a username and sees the list narrow.

**Tests to create:**

| Test | Input | Assertion | Informed by |
| --- | --- | --- | --- |
| `test_admin_area_lists_realm_users` | signed-in admin, seeded realm | the rendered list contains the seeded accounts | REPL: list, count, and search all available to the scoped service account |
| `test_user_list_pages_rather_than_returning_everything` | a realm seeded past one page | the first response holds exactly one page and offers a way to reach the next | |
| `test_search_narrows_the_list_to_matching_users` | a search fragment matching one seeded account | only matching users are listed | REPL: `?search=ali` returned `['alice']` |
| `test_user_list_reads_from_the_provider_not_a_local_table` | a user created directly in the provider, bypassing the app | the app's list includes them without any sync step | spec: the provider is the system of record; a mirror would fail this |

**Done when:** the tests above pass. All must be red when created.

**Depends on:** CUJ-03

**Beads:** `htmx-litestar-pg-keycloak-y23`

---

## CUJ-09: Admin manages a user's whole lifecycle and sees each change immediately

**Actor:** admin user
**Trigger:** admin acts on a user from the admin area
**Journey:**
1. Admin creates a user.
2. Admin edits their details, disables and re-enables them, and triggers a password reset.
3. Admin grants the admin role, then revokes it.
4. Admin forces the user's sign-out, then deletes them.
5. System reflects each change in the list without the admin reloading anything by hand.

**Tests to create:**

| Test | Input | Assertion | Informed by |
| --- | --- | --- | --- |
| `test_admin_creates_a_user_who_can_then_sign_in` | a new username and password set through the admin area | that account completes a full sign-in | |
| `test_editing_one_field_leaves_the_others_intact` | an edit submitting only a changed surname | surname changes and username, email, given name, and enabled state are unchanged | REPL: the provider's user update is a genuine merge — a partial body left every other field intact |
| `test_disabling_a_user_prevents_sign_in_and_enabling_restores_it` | a seeded account, disabled then enabled | sign-in fails while disabled and succeeds after re-enabling | |
| `test_granting_the_admin_role_admits_the_user_to_the_admin_area` | a plain user granted the role, then revoked | admitted after the grant, refused after the revoke | |
| `test_forced_sign_out_invalidates_the_users_active_session` | a user with a live session, signed out by an admin | their next protected request is refused | |
| `test_deleting_a_user_removes_them_from_the_list` | a created user, then deleted | absent from the list and unable to sign in | |
| `test_password_reset_requires_the_user_to_set_a_new_one` | a reset triggered as temporary | the user's next sign-in requires setting a new password | |

**Done when:** the tests above pass. All must be red when created.

**Depends on:** CUJ-08

**Beads:** `htmx-litestar-pg-keycloak-maw`, `htmx-litestar-pg-keycloak-gdq` (follow-up: provider refusals surface as a bare 500)

---

## CUJ-10: Non-admin is refused the admin area, not merely shown less of it

**Actor:** end user without the admin role
**Trigger:** a plain user requests the admin area's address directly
**Journey:**
1. Plain user signs in and sees no admin entry in the navigation.
2. Plain user requests the admin address anyway, having guessed or been sent it.
3. System refuses the request.

**Tests to create:**

| Test | Input | Assertion | Informed by |
| --- | --- | --- | --- |
| `test_direct_request_to_admin_area_is_refused_for_non_admins` | signed-in plain user requesting the admin address | refused with a forbidden status, and the response body carries no user data | |
| `test_admin_role_is_read_from_a_token_that_actually_carries_it` | an admin's session | the role is found and the admin is admitted | REPL: by default the role sits in the access token and is **absent** from the ID token, so an implementation reading only the ID token admits nobody |
| `test_admin_navigation_entry_is_absent_for_non_admins` | signed-in plain user on the landing page | no link to the admin area is rendered | |
| `test_every_admin_action_is_refused_for_non_admins_not_just_the_index` | plain user requesting each admin action address directly | each is refused | |

**Done when:** the tests above pass. All must be red when created.

**Depends on:** CUJ-08

**Beads:** `htmx-litestar-pg-keycloak-9or`

---

## CUJ-11: Operator restarts without losing work, and resets deliberately

**Actor:** operator
**Trigger:** operator restarts the stack, and separately chooses to discard state
**Journey:**
1. Operator creates a user through the admin area.
2. Operator stops and restarts the stack; the created user is still there.
3. Operator runs the documented reset command.
4. System discards all state and returns to the seeded baseline.

**Tests to create:**

| Test | Input | Assertion | Informed by |
| --- | --- | --- | --- |
| `test_restart_preserves_users_created_through_the_admin_area` | a user created, then stack stopped and started | the user is still present after restart | REPL: state was lost when containers were recreated without a named volume, which is why this test exists |
| `test_reset_returns_the_realm_to_the_seeded_baseline` | a created user, then the reset command | the created user is gone and the seeded accounts are back | |
| `test_editing_the_seed_has_no_effect_without_a_reset` | seed file gaining a user, then a plain restart | the new user is absent, and the up command says so rather than staying silent | REPL: the log states `Strategy: IGNORE_EXISTING` / `Realm 'appdev' already exists. Import skipped`; a seed edit had no effect and gave no warning |
| `test_warm_restart_is_materially_faster_than_a_cold_one` | a warm restart against an existing volume | readiness is reached in well under the cold-start time | REPL: cold 22.0s, warm 5.6s |

**Done when:** the tests above pass. All must be red when created.

**Depends on:** CUJ-09

**Beads:** `htmx-litestar-pg-keycloak-6gg`

---

## CUJ-12: Operator gets a loud failure rather than a half-working site

**Actor:** operator
**Trigger:** the app starts with configuration missing or a dependency unreachable
**Journey:**
1. Operator starts the app with a required setting absent, or with the provider or database down.
2. System refuses to start, names what is wrong, and exits non-zero.
3. Operator does not discover the problem later via a page that renders but cannot authenticate.

**Tests to create:**

| Test | Input | Assertion | Informed by |
| --- | --- | --- | --- |
| `test_missing_required_configuration_aborts_startup` | a required setting removed | startup raises, the message names the missing setting, and no server begins serving | |
| `test_unreachable_provider_aborts_startup` | provider address pointing nowhere | startup fails rather than serving pages that cannot authenticate | |
| `test_unreachable_database_aborts_startup` | database address pointing nowhere | startup fails | |
| `test_changed_seed_against_an_existing_volume_warns_on_startup` | seed file differing from what was imported | the up path emits a warning naming the reset command | REPL: the inert-seed trap is silent by default |

**Done when:** the tests above pass. All must be red when created.

**Depends on:** CUJ-01

**Beads:** `htmx-litestar-pg-keycloak-6uc`

---

<!--
Checks before finishing:
  Twelve actor-outcome pairs in spec.md, twelve CUJs here.
  Every CUJ has a test table with real inputs and real assertions.
  Every "Done when" names tests and nothing else.
  Slices are vertical: each runs actor -> HTTP -> auth layer -> provider/database -> observable result.
  Dependencies are sparse and name only true blockers, not shared code.
  The four measured breakages each have a test that a naive implementation fails:
    silent htmx dead click        -> CUJ-06 test_htmx_request_with_dead_session_returns_hx_redirect_not_a_302
    roles absent from ID token    -> CUJ-10 test_admin_role_is_read_from_a_token_that_actually_carries_it
    audience is account           -> CUJ-03 test_access_token_audience_is_the_app_client_not_account
    issuer varies with hostname   -> CUJ-03 test_issuer_is_pinned_across_browser_and_internal_hostnames
  No CUJ is blocked: spec.md carries no unresolved judgment questions.
-->
