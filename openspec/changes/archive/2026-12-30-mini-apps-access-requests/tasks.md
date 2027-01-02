# Tasks

## 1. Notifications: Mini Apps as a sender

- [x] 1.1 Add `/mini-apps/` to the service worker's `PREFIXES` and a `mini-apps` sender to the notifications service's sources; verify with `tests/run-sidecar.sh notifications`: a Mini Apps payload under `/mini-apps/` with a `mini-apps-` tag is accepted, one linking to `/vault/` or tagged `vault-` is refused, and the worker's `node --test` opens `/mini-apps/requests`
- [x] 1.2 Add `MINI_APPS lollo-mini-apps` to `NOTIFY_SOURCES`, so `ensure_notify_secrets` makes `NOTIFY_TOKEN_MINI_APPS` and `notify_profiles` runs `lollo-notifications` with the profile; give the token to `lollo-notifications` in `compose/notifications.yml`; verify `tests/run.sh test_notify_` and `test_check_notifications` cases for Mini Apps holding another sender's token and for a stack with only `lollo-mini-apps`
- [x] 1.3 Update `notifications/README.md` (senders, prefixes) and `docs/notifications.md`; verify `node scripts/check-doc-links.mjs`

## 2. Store: access requests

- [x] 2.1 Add the `requests` table and the `request_notices` table (last notice per app); `service.request_access` (one transaction: drop for unknown app, owner, grant, pending, decline within 30 days, 20 pending; otherwise store and say whether a notice is due within the hour); verify store and service tests for each `mini-apps/access-requests` storage and limit scenario
- [x] 2.2 `service.approve_request` (grant through `share` with its limit, delete the request, in one transaction), `service.decline_request` (keep for 30 days), expiry of pending requests after 14 days, deletion with the app, pending counts per app; verify the approve, decline, grant-limit and expiry scenarios as service tests
- [x] 2.3 Log request outcomes with the app id only; verify a test that no log line from a request holds the requester's email

## 3. Two listeners

- [x] 3.1 Split `create_app` into an apps app and an owner app, each with its own `Authenticator` (apps: `CF_ACCESS_AUD`, `PUBLIC_ORIGIN`, any email; owner: `OWNER_ACCESS_AUD`, `OWNER_ORIGIN`, `ALLOWED_USERS` only), and run both uvicorn servers in one process on ports 8000 and 8001; verify tests that each listener refuses the other's token (an owner's included) and that settings refuse an owner audience equal to the apps audience
- [x] 3.2 Move the owner pages and forms to the owner app under `/mini-apps/` (list, `/mini-apps/a/<id>` with publish, share, unshare, restore, delete, export), with lollo page headers (`check_fetch`, COOP, no script, CSRF); remove them from the apps app; verify page tests for each form on the owner listener and that the old `/a/<id>/manage` routes no longer exist on the apps listener
- [x] 3.3 Apps host root lists the apps a person can open (all for an owner, with a link to `/mini-apps/`); the shell shows owners a **Manage** link to `OWNER_ORIGIN/mini-apps/a/<id>`; owner pages link to `APPS_ORIGIN/a/<id>/`; verify page tests for owner and invitee
- [x] 3.4 MCP results add the app's page URL on the lollo host; verify tool tests
- [x] 3.5 Update `mini-apps/README.md`: Files, the request flow diagram, How it plugs in, and Rules ("Apps never run on Lettuce's host or the lollo host" with the owner listener, "Denied says nothing"); verify `node scripts/check-doc-links.mjs`

## 4. Request and approval pages

- [x] 4.1 "No access" page on every `/a/<id>/` route offers **Request access** (a form with the CSRF token, no email field) whether or not the app exists; `POST /a/<id>/request` checks Fetch Metadata, origin and token, calls `request_access`, and always answers the same 200 "Request sent" page; the notification goes out in a background task after the response; verify tests that the answers for an unknown app, a new request, a repeat, a declined person and a full app are byte for byte equal, and that a cross-site post stores nothing
- [x] 4.2 Send the notice with `lollo_common.notify.Notifier` and `NOTIFY_TOKEN_MINI_APPS` (title `Access request`, body with the email and cleaned app name, link `/mini-apps/requests`, tag `mini-apps-request-<id>`); a failed send leaves the request stored; verify tests with a stub notifications service for the first notice, the hourly limit and the service being down
- [x] 4.3 Requests page `/mini-apps/requests` on the owner listener: each pending request with email, app name and time, a role choice and Approve, and Decline; pending counts on the list and each app's page; verify page tests for approve as editor, decline, and the grant limit
- [x] 4.4 Add a README rule "Requests reveal nothing and reach no agent", and check that no MCP tool lists or answers requests; verify the tool-list test and `node scripts/check-doc-links.mjs`

## 5. lolloctl: routes, checks, one-time PIN

- [x] 5.1 `compose/mini-apps.yml`: expose port 8001; add `OWNER_ACCESS_AUD` (from `CF_LOLLO_AUD`), `OWNER_ORIGIN` (from `LOLLO_ORIGIN`), `ALLOWED_USERS` and `NOTIFY_TOKEN` (from `NOTIFY_TOKEN_MINI_APPS`; `Notifier` defaults to the service's address); update its header comment ("makes no connection of its own"); verify `tests/run.sh test_compose_` renders
- [x] 5.2 `PROFILE_ROUTES` gains `lollo-mini-apps ^/mini-apps(/|$) http://lollo-mini-apps:8001`; verify `tests/run.sh test_cf_tunnel_` asserts the route on the lollo host and the apps host's routes unchanged, and the landing page test shows the `/mini-apps/` link (Mini Apps joins `SENDERS`, `LABELS` and `landing.yml`'s profiles; `LOLLO_APPS_ORIGIN` is unset)
- [x] 5.3 `check_lollo_audience` reads `OWNER_ACCESS_AUD` and `OWNER_ORIGIN` for `lollo-mini-apps`; `check_mini_apps` refuses an owner audience other than `CF_LOLLO_AUD` or equal to `CF_APPS_AUD`, and any sender token but its own; verify new `test_check_mini_apps_*` and `test_check_lollo_audience_*` cases
- [x] 5.4 `init_cloudflare` looks up the one-time PIN login method and stores `CF_OTP_IDP_ID`, or leaves it empty with a note; verify `tests/run.sh test_init_` with the stub listing and not listing it
- [x] 5.5 `cf_app_body` and `cf_open_policy_body` take a list of login methods: the apps policy includes each (no `require`), the apps application allows each with `auto_redirect_to_identity: false`, and Lettuce's and the lollo's applications stay Google-only with the redirect; `create_apps_access` and `route_stack` pass `CF_OTP_IDP_ID` when set; verify `tests/run.sh test_cf_` body assertions and `test_apply_`/`test_profiles_` call order
- [x] 5.6 Update `lib/README.md` (the apps host, the second listener's route) and CONTRIBUTING's "What `check_stack` enforces"; run `shellcheck -x` on the changed scripts and the full `tests/run.sh`

## 6. Guides, diagrams and directives

- [x] 6.1 `docs/mini-apps.md`: signing in with Google or a code, asking for access, approving on `/mini-apps/requests`, managing from the lollo host, the requester's email on the lock screen; regenerate `mini-apps-flow` (svg and html); verify `node scripts/check-doc-links.mjs`
- [x] 6.2 `docs/cloudflare-setup.md`: a new sub-step for one-time PIN (existing step numbers unchanged), then `lolloctl init` and `apply`; Zero Trust seats and how to free them; verify the tests that assert step numbers still pass
- [x] 6.3 ARCHITECTURE.md, docs/architecture.md and `lollo-rozzo-overview`: the `/mini-apps/` route, port 8001, and Mini Apps to `lollo-notifications`; verify `node scripts/check-doc-links.mjs`
- [x] 6.4 Root `AGENTS.md` (Mini Apps and Notifications directives) and the Mini Apps skill's wording (publish and share on the app's page on the lollo host); verify `tests/run-sidecar.sh` for agent-skills if it checks the skill, and `node scripts/check-doc-links.mjs`

## 7. End to end

- [x] 7.1 Run `tests/run-sidecar.sh mini-apps`, `tests/run-sidecar.sh notifications`, `tests/run-sidecar.sh landing`, `tests/run.sh` and `tests/run-egress-acceptance.sh`; all pass
- [x] 7.2 On `lollito` (tests/local-stack.md): sign in to the apps host with a one-time PIN as a stranger, request access, get the notification, approve on `/mini-apps/requests`, open the app; check that an apps-host token is refused on `/mini-apps/` and that the stranger's request answer is the same for an unknown app id; record the one-time PIN claim check from design.md's open question in the guide's notes
- [x] 7.3 Repeat the README's browser check for the shell (its **Manage** link changed); update its notes
