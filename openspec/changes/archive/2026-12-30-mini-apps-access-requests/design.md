# Design

## Context

See proposal.md for why. What shapes the design:

- **The apps host is open, and the service is the only lock.** Its Access policy lets in everyone who signs in with Google (`cf_open_policy_body`: include everyone, require the Google login method). `lollo-mini-apps` admits any email (`Authenticator(any_email=True)`) and decides per app. Today the owner's forms (`/a/<id>/manage`, `publish`, `share`, `unshare`, `restore`, `delete`, `export`) sit behind that same open gate, guarded only by `service.is_owner`.
- **The lollo host's Access policy is `ALLOWED_USERS`.** Every lollo service there checks `CF_LOLLO_AUD`, the lollo origin and the email again, and `check_lollo_audience` holds that for every service in `lollo_services`, which is built from `PROFILE_ROUTES`.
- **lolloctl's API token reads login methods but cannot create them.** It has "Access: Organizations, Identity Providers, and Groups Read" (docs/cloudflare-setup.md, step 5). `init_cloudflare` finds the Google login method and stores `CF_GOOGLE_IDP_ID` in `config.env`.
- **Notifications already have senders, a client and a service worker.** `lollo_common.notify` derives a sender's link prefix and tag from its source name (`/<source>/`, `<source>-`). `NOTIFY_SOURCES` lists the senders and their profiles, and the service worker's `PREFIXES` lists what a tap may open.
- **`add-mini-apps` is not released.** Routes can move without redirects or data migration.

## Goals / Non-Goals

**Goals:**
- The controls that widen access, change code or destroy data sit behind two locks: Access's `ALLOWED_USERS` policy and the service's owner check.
- A refused person can ask for access. Asking reveals nothing about whether the app exists.
- A token from one host never opens the other host's pages, even inside one container.

**Non-Goals:**
- Hiding timing differences below the cost of one small SQLite write: app ids are unguessable, and the answer's content and status are identical.
- Telling a requester the outcome: the service sends no email, and the requester learns by opening the app again.
- Letting a requester pick a role.

## Decisions

### D1. One-time PIN on the apps host only, if the operator has turned it on
The operator turns on Cloudflare's one-time PIN login method in Zero Trust (a new sub-step in docs/cloudflare-setup.md; existing step numbers stay). `init_cloudflare` looks it up (`type == "onetimepin"`) and stores `CF_OTP_IDP_ID` in `config.env`, or leaves it empty and says Mini Apps guests will need Google. lolloctl creates no login method: its token can't, and one is account-wide (Cloudflare allows one one-time PIN method per account).

The apps host's policy becomes `include: [{login_method: Google}, {login_method: one-time PIN}]`, with no `require`. `require` rules must all match, so adding a second one would lock everyone out. Its Access application lists both in `allowed_idps`, with `auto_redirect_to_identity: false` so Access shows the choice. `cf_app_body` takes a list of login methods: Lettuce's and the lollo's applications pass Google only and keep the automatic redirect. `cf_open_policy_body` takes the same list. `route_stack` and `create_apps_access` pass Google plus `CF_OTP_IDP_ID` when it is set. Because `apply` already runs `route_stack`, `lolloctl init` followed by `apply` updates existing stacks.

Identity stays the email in the token, so `hal@example.com` by Google and by one-time PIN is one person: one grant, one `mine`.

*Alternatives:* lolloctl creates the one-time PIN method (rejected: a write scope on account-wide login methods, for one feature); a per-stack switch (rejected: the method is account-wide anyway, and a host-wide `config.env` value matches `CF_GOOGLE_IDP_ID`).

### D2. Owner pages on the lollo host, from a second listener in the same container
`lollo-mini-apps` runs two uvicorn servers in one process, sharing one `Service` and `Store`:

- **apps listener, port 8000** (unchanged audience): `CF_ACCESS_AUD = CF_APPS_AUD`, `PUBLIC_ORIGIN = APPS_ORIGIN`, any email. Routes: `/` (apps the person can open), `/a/<id>/` (shell), `/a/<id>/doc`, `/a/<id>/api`, `/a/<id>/request`, `/static/`, and `/mcp` and `/healthz`, which are never tunnelled.
- **owner listener, port 8001**: `OWNER_ACCESS_AUD = CF_LOLLO_AUD`, `OWNER_ORIGIN = LOLLO_ORIGIN`, emails in `ALLOWED_USERS` only (`Authenticator` without `any_email`). Routes under `/mini-apps/`: the list (`/mini-apps/`), each app's page (`/mini-apps/a/<id>`) and its forms (`publish`, `share`, `unshare`, `restore/<n>`, `delete`, `export`), the requests page (`/mini-apps/requests`) and its forms (`/mini-apps/requests/<rid>/approve`, `/decline`), and the stylesheet. Every page is a lollo page: `check_fetch`, COOP, `script-src 'none'`, `frame-ancestors 'none'`, forms with a CSRF token.

Each listener builds its own Starlette app with its own `Authenticator`, so neither can reach the other's routes or accept the other's audience. Templates move with their routes. The shell gets a **Manage** link for owners to `LOLLO_ORIGIN/mini-apps/a/<id>`, and the owner pages link to `APPS_ORIGIN/a/<id>/` to open an app. Draft viewing stays on the apps host, because that is where apps run.

Wiring: `PROFILE_ROUTES` gains `lollo-mini-apps ^/mini-apps(/|$) http://lollo-mini-apps:8001`, so the landing page links to it and `LOLLO_PROFILES` includes it. `check_lollo_audience` reads `OWNER_ACCESS_AUD` and `OWNER_ORIGIN` for `lollo-mini-apps` instead of `CF_ACCESS_AUD` and `PUBLIC_ORIGIN`. `check_mini_apps` also refuses an owner audience other than `CF_LOLLO_AUD`, or one equal to `CF_APPS_AUD`. The MCP results get the owner URL from `OWNER_ORIGIN`.

*Alternatives:* one listener that routes by `Host` (rejected: one mistake in a route table would put a control behind the open gate); a second container (rejected: two writers on one SQLite file, and `mini-apps-data` would be mounted twice, against the folder's rule); keep management on the apps host and add Access policies per path (rejected: the open host would still carry the controls, and per-path Access applications are more Cloudflare state for lolloctl to keep in step).

### D3. The request button and the same answer every time
The "no access" page on `/a/<id>/` (and its sub-routes) carries a form posting to `/a/<id>/request` with the person's CSRF token. The handler checks Fetch Metadata, the origin and the token as every apps form does, then always renders the same "Request sent" page with status 200. Before rendering, `service.request_access(app_id, email)` runs one transaction and decides:
- no such app, an owner, an existing grant, a pending request, a decline within 30 days, or 20 pending on the app: store nothing;
- otherwise: insert the request, and mark whether a notification is due (none sent for this app in the last hour).

If one is due, the notification goes out in a background task after the response, so the notifications service's latency never shows in the answer. The email comes only from the verified token. The form carries no email.

### D4. Requests in the store
A `requests` table: `(id, app, email, created, state, decided)`, with `state` `pending` or `declined`, unique on `(app, email)`, deleted with the app. Pending requests older than 14 days and declines older than 30 days are ignored on read and pruned on the next write. Approving runs `service.share` (same grant limit, same lower-casing) and deletes the request in one transaction. Declining sets `state = declined`. The last notice time per app is in a table of its own, `request_notices` (`app`, `sent`), deleted with the app, so a restart doesn't notify again and `apps` needs no migration. Backups carry the table with the rest of `mini-apps-data`.

### D5. Mini Apps as a notification sender
`NOTIFY_SOURCES` gains `MINI_APPS lollo-mini-apps`, so `ensure_notify_secrets` makes `NOTIFY_TOKEN_MINI_APPS`, `lollo-notifications` runs with the profile, and `check_notifications` holds who has the token. `compose/mini-apps.yml` gives the service its token as `NOTIFY_TOKEN` (from `NOTIFY_TOKEN_MINI_APPS`); `Notifier` defaults to the service's address, so no `NOTIFY_URL`. `check_notify_secrets` already refuses a sender holding another's token. Both services are already on `default`, so no network changes. Mini Apps becomes a lollo page: the landing page links to `/mini-apps/` like the others, `landing.yml` gains the profile, and the landing service's old `APPS_ORIGIN` (`LOLLO_APPS_ORIGIN`) goes, unset by `up` on existing stacks. The service uses `lollo_common.notify.Notifier` like the other senders. The payload:
- title `Access request`; the service prefixes the sender's label;
- body `hal@example.com asks to use "Budget"`, with the app's name cleaned and cut to one line;
- link `/mini-apps/requests`;
- tag `mini-apps-request-<app id>`, so a newer notice replaces an older one for the same app on the device.

The service worker's `PREFIXES` gains `/mini-apps/`. `check_payload` needs no change, since it derives the prefix from the source name.

### D6. Docs and rules
- `mini-apps/README.md`: "Apps never run on Lettuce's host or the lollo host" gains the owner listener and why it serves no app; "Denied says nothing" gains the request answer; a new rule, "Requests reveal nothing and reach no agent"; the request flow diagram.
- `notifications/README.md` and `docs/notifications.md`: the new sender and prefix.
- `docs/mini-apps.md`: signing in with a code, asking for access, managing from the lollo host, and that a request shows the requester's email on the lock screen.
- `docs/cloudflare-setup.md`: the new one-time PIN sub-step, and Zero Trust seats.
- Root `AGENTS.md`: the Mini Apps and Notifications directives (senders list, owner pages on the lollo host).
- ARCHITECTURE.md, docs/architecture.md, `lollo-rozzo-overview` and the Mini Apps flow diagram: the new route, port and notification arrow.

## Risks / Trade-offs

- [A stranger can now sign in with any email, so more people reach the service] → the apps listener exposes no control. Requests are capped per app and per person. Body caps apply, and the operator can add Cloudflare rate limiting.
- [Each sign-in may use a Zero Trust seat, and one-time PIN makes that easier for strangers] → the guide explains seat expiry and removing users. Watch it on the test stack before release.
- [Two audiences in one process] → two apps with separate `Authenticator`s and route tables. Tests send each listener the other's token, an owner's included. `check_lollo_audience` and `check_mini_apps` hold the configuration.
- [The notification shows a requester's email on the lock screen] → the guide says so. The body holds only the email and the app's name.
- [Request spam rings the owner's devices] → at most one notice per app per hour, plus the notifications service's own per-sender cap.
- [A one-time PIN proves only control of a mailbox] → the same trust sharing by email already gives. The owner sees the exact address before approving.
- [Approving is one click and could follow a misread address] → the page shows the full address and the app's name. Revoking is one click on the app's page.

## Migration Plan

`add-mini-apps` is unreleased, so this lands before any stack has the old routes. For operators: turn on one-time PIN in Zero Trust if wanted, run `lolloctl init` to record it, then `lolloctl apply` (or `profiles`) to update the apps host's policy and application and route `/mini-apps/` on the lollo host. A stack with the profile gets `NOTIFY_TOKEN_MINI_APPS` and `lollo-notifications` at its next `up`. Rollback: unset `CF_OTP_IDP_ID` and `apply`, which brings the apps host back to Google only. The requests table is ignored by older code.

## Open Questions

- Whether Cloudflare's one-time PIN tokens carry the email in the same claim and case as Google's. The `lollito` stand-in mints its own tokens, so it can't tell (tests/local-stack.md says so); it stays to check on a real account. If the case differs, the lower-casing already in place covers it; if the claim differed, every one-time PIN sign-in would be refused, not let in.
