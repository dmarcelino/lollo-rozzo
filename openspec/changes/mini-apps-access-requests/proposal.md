# Proposal

## Why

Sharing a Mini App works only one way today. The owner has to know a person's Google account email before that person can open the app, and someone without a Google account can't use it at all. When the owner sends a link first, the person signs in, gets a "no access" page and can do nothing from there, and the owner never learns they tried.

Widening the apps host to any email also changes what Access protects there. Today the owner's controls (share, publish, restore, delete, export) sit on the apps host, where Access lets in anyone. Only the service's owner check guards them. Before more people can sign in there, those controls should move to a host where Access itself lets in only the owners.

## What Changes

- **One-time PIN on the apps host.** The apps host's Access application accepts Cloudflare's one-time PIN (a code sent by email) as well as Google, so anyone with an email address can sign in. Lettuce's host and the lollo host keep Google only. `lolloctl init` records the account's one-time PIN login method when the operator has turned it on; without it, the apps host stays Google-only.
- **Access requests.** A signed-in person whom an app refuses gets a **Request access** button on the "no access" page. Pressing it always answers "Request sent", whether or not the app exists. The service stores the request, and notifies the owner, only when the app exists. Requests are limited: one pending request per person per app, at most 20 pending per app, and a declined person can't ask again for 30 days. A pending request expires after 14 days, and the owner is notified at most once an hour per app.
- **The owner approves on the page.** A new requests page lists pending requests. The owner chooses **view** or **edit shared data** and approves, or declines. Approving adds a grant, as sharing by email does. The notification has no buttons: tapping it only opens the requests page.
- **Mini Apps becomes a notification sender**, with a token of its own (`NOTIFY_TOKEN_MINI_APPS`), links under `/mini-apps/` and tags starting `mini-apps-`. Its only outbound request is to `lollo-notifications`.
- **BREAKING (unreleased): owner management moves to the lollo host.** Managing apps moves to `/mini-apps/` on the lollo host: the owner's list of apps, each app's page (publish, sharing, versions, restore, export, delete) and the requests page. The apps host keeps the start page (the apps a person can open), the shell, the app documents, the shell's API and the request button. The `add-mini-apps` change has not been released, so no stack has links or bookmarks to the old routes.
- **One container, two listeners.** `lollo-mini-apps` serves the apps host on port 8000 and accepts only the apps audience (`CF_APPS_AUD`). It serves the lollo host's `/mini-apps/` on a second port, which accepts only the lollo audience (`CF_LOLLO_AUD`) and the stack's owners. A token for either host is refused on the other.
- **The landing page links to `/mini-apps/`**, like every other lollo page.

Not in this change: anonymous or public links, a role chosen by the requester, approving from the notification, emailing the requester, and one-time PIN on Lettuce's host or the lollo host.

## Capabilities

### New Capabilities

- `mini-apps/access-requests`: how a refused person asks for access to an app, why the answer never shows whether the app exists, the limits on requests, the owner's notification, and approving or declining on the requests page.

### Modified Capabilities

- `mini-apps/sharing`: the apps host accepts any email (Google or one-time PIN), not only Google accounts. Sharing, deleting and the owner's list of apps move to the lollo host. The apps host's start page lists only the apps a person can open.
- `mini-apps/isolation`: management pages are served on the lollo host under `/mini-apps/`, where no app document or shell is ever served. The service has two listeners, one for each audience. Its one outbound request goes to the notifications service.
- `mini-apps/agent-tools`: no tool reads or answers access requests, and save results also give the app's management page.
- `notifications/delivery`: Mini Apps becomes a sender: the notifications service runs with its profile, and it gets its own token and the `/mini-apps/` prefix.
- `notifications/devices`: a tap can open `/mini-apps/`.

## Impact

- **Code:** `mini-apps/` (a second ASGI app and listener; the owner's pages and their templates move to it; a requests table, page and limits; the request button; a notifications client); `lollo-common/` (`check_payload` and the service worker's prefixes); `notifications/` (the new sender); `lib/` (`PROFILE_ROUTES` gains `/mini-apps/` to the second port; `NOTIFY_SOURCES` gains Mini Apps; `check_lollo_audience` and `check_mini_apps` cover both listeners; `init_cloudflare` records the one-time PIN login method; the apps host's policy and application list both login methods); `compose/mini-apps.yml` (second port, lollo audience and origin, sender token); `landing/` (the link).
- **Tests:** `tests/run.sh` for the routes, checks, policy and application bodies; `tests/run-sidecar.sh mini-apps` (each listener refuses the other's token, request answers match whether or not the app exists, request limits, the notification); `tests/run-sidecar.sh notifications` for the new sender and prefix.
- **Docs:** `docs/mini-apps.md` (requests, signing in with a code, where to manage) and its flow diagram, `docs/cloudflare-setup.md` (a new sub-step to turn on one-time PIN; existing step numbers stay), `docs/notifications.md`, the `mini-apps`, `notifications` and `lib` READMEs and their Rules, ARCHITECTURE.md, docs/architecture.md, the `lollo-rozzo-overview` diagram, and the skill's wording about where the person publishes.
- **Cloudflare:** one more login method on each apps host's Access application. Every person who signs in may use a Zero Trust seat, and a one-time PIN login makes that easier for strangers; the guide says how to free seats.
- **Upstream Lettuce:** untouched.
