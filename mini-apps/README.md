# mini-apps

The Mini Apps sidecar: small web apps agents write for the person (a shopping list, a budget with charts, a trip planner), which run as untrusted code in a sandbox on a host of their own, keep their data between visits, and can be shared with other people by email, who may also ask for access. It is Python (Starlette, Jinja, the MCP SDK) with a little JavaScript (the shell and the SDK), runs as the `lollo-mini-apps` service behind the `lollo-mini-apps` profile, and serves the stack's third host, `<name>-apps.<domain>`, where the apps run, and its owners' pages under `/mini-apps/` on the lollo host, where they are managed. How people use it, and its security model, are in [docs/mini-apps.md](../docs/mini-apps.md); the design record is the OpenSpec changes `add-mini-apps` and `mini-apps-access-requests` (`openspec/changes/`, then its archive).

## Files
| Path | What it does |
|---|---|
| `Dockerfile` | `libs` downloads the two libraries apps may use from the npm registry and checks each tarball's SHA-512 (`HTM_*`, `CHARTJS_*`); `base` installs `lollo-common` from its build context, then this package, then the libraries into `/app/libs`; `test` adds pytest, httpx and `tests/`; the final stage runs as uid 10006, which owns `/data` so the named volume inherits it |
| `libs.py` | Used by the `libs` stage only: fetches each pinned tarball, checks its SHA-512 and extracts the one file served |
| `.dockerignore` | Caches and build output, kept out of the image and of its content tag |
| `pyproject.toml` | The package and its pinned dependencies |
| `src/lollo_mini_apps/__main__.py` | Entry point: settings, the libraries, store, service, the notifier, and two uvicorn servers in one process without an access log: the apps listener on 8000 and the owner listener on 8001; if one stops, both do |
| `src/lollo_mini_apps/config.py` | `INTERNAL_NAME`, every limit (the access requests' too), `LIBRARIES` (name, file, global), `Settings` from the environment, with each listener's audience and origin |
| `src/lollo_mini_apps/store.py` | SQLite on `/data`: apps (newest and published version, the data's position), versions, grants, records (in the `live` or `preview` space; one row per scope, person, collection and id, with no person on `shared`), snapshots, previews, access requests and the last notice per app; revisions from one counter per app |
| `src/lollo_mini_apps/steps.py` | Migration steps: the closed set, their validation, their plain-words description, and applying them to every record |
| `src/lollo_mini_apps/service.py` | The rules: roles, the agents' operations, data calls in the three scopes (`shared`, `mine`, `each`), publishing, previews, restore, sharing, removing one person's entries, access requests, delete, export |
| `src/lollo_mini_apps/lint.py` | The save warnings: a text check of a version's HTML for code that cannot work in the sandbox (dialogs, network calls, outside addresses, `mailto:` links, frames, the browser's storage, no title, a library used but not named, an unknown scope), one fixed sentence per kind |
| `src/lollo_mini_apps/document.py` | The app document: the version's HTML with the SDK and its libraries inlined after `<head>`, and its policy (`document_csp`, `PERMISSIONS`) |
| `src/lollo_mini_apps/app.py` | Two Starlette apps. `create_app`, the apps listener: the list of apps, the shell, the frame-only document route, the shell's JSON API, the no-access page and its request form, `/static/`, `/mcp`, `/healthz`. `create_owner_app`, the owner listener: under `/mini-apps/`, the owners' list, each app's page and its forms (with the confirmation before one person's entries go), the access requests, and the same stylesheets |
| `src/lollo_mini_apps/mcp_tools.py` | The MCP tools |
| `src/lollo_mini_apps/static/shell.js` | The shell's bridge between the app's frame and the service |
| `src/lollo_mini_apps/static/sdk.js` | The `lollo` SDK, inlined into every app document; it also replaces `alert`, `confirm` and `prompt` and shows them, and uncaught errors, in a banner inside the app's frame |
| `src/lollo_mini_apps/static/app.css`, `templates/` | The pages (Jinja) and their stylesheet |
| `src/lollo_mini_apps/logs.py`, `icons.py` | Logging to stdout (never app code, record values or emails), the icon drawn at first use |
| `tests/` | pytest (the rules, the web layer, the tools) and `node --test` (the shell and the SDK, with fake windows) |

## How a request flows
What a person sees, from a request in chat to an app shared and republished, is the guide's flow diagram, [mini-apps-flow.svg](../docs/diagrams/mini-apps-flow.svg) (interactive: [mini-apps-flow.html](../docs/diagrams/mini-apps-flow.html)); the stack's wiring is in [lollo-rozzo-overview](../docs/diagrams/lollo-rozzo-overview.svg). One request, inside the service:

```
browser (owner or invitee)
   |  https://<name>-apps.<domain>/a/<id>/      Access: Google or a one-time PIN, audience CF_APPS_AUD
   v
shell page (ours: script-src 'self', labels, Manage for the owner)
   |  <iframe sandbox="allow-scripts allow-forms" src="/a/<id>/doc">
   v
app document (agent-written, opaque origin, no network, SDK and libraries inlined)
   |  postMessage {lollo: 1, id, call, args}
   v
shell.js  -- checks the frame and the call -->  POST /a/<id>/api  (Fetch Metadata, Origin, CSRF header)
                                                    |
                                                    v
                                     service.py: the person's role, version, space
```
A person with no access gets the no-access page instead of the shell, the same whether or not the app exists:

```
browser (anyone signed in)
   |  POST https://<name>-apps.<domain>/a/<id>/request   (form: CSRF token only; the email is the token's)
   v
service.request_access: stores a request only for a real app, a person without access,
   |  not asked, not declined these 30 days, fewer than 20 waiting; at most one notice an hour per app
   v
"Request sent", the same page every time  --then, in the background-->  Notifier -> lollo-notifications:8000
                                                                           -> the owner's devices
owner (ALLOWED_USERS)
   |  https://<name>-lollo.<domain>/mini-apps/requests   Access: the lollo's, audience CF_LOLLO_AUD
   v
owner listener :8001: approve as viewer or editor (service.share), or decline
```
Agents reach `http://lollo-mini-apps:8000/mcp` on the `agents` network, for code only.

## How it plugs in
- **Overlay:** [compose/mini-apps.yml](../compose/mini-apps.yml) defines `lollo-mini-apps` (image `${LOLLO_IMAGE_MINI_APPS:-lollo-mini-apps:local}`: from a clone, built from this directory with the `lollo-common` build context; in a release, the published image named in [release/images](../release/README.md#files)): uid 10006, read-only root, `/tmp` as tmpfs, every capability dropped, `no-new-privileges`, memory and process limits, on `default` and `agents`.
- **Host:** the stack's third host, `APPS_HOSTNAME` (`<label>-apps.<domain>`), with an Access application and policy of its own (`CF_APPS_APP_ID`, `CF_APPS_AUD`, `CF_APPS_POLICY_ID`, `CF_APPS_DNS_RECORD_ID`), made the first time a stack's list gains the profile ([lib/README.md](../lib/README.md#the-apps-host)). The policy includes everyone who signs in with Google, or with Cloudflare's one-time PIN (a code sent to any address) when the account has that login method (`CF_OTP_IDP_ID`); the service decides per app.
- **Tunnel:** `cf_tunnel_configure` routes `^/((a|static)/.*)?$` on the apps host to `http://lollo-mini-apps:8000`, and `^/mini-apps(/|$)` on the lollo host to `http://lollo-mini-apps:8001` (`PROFILE_ROUTES`), with the profile on; `/mcp` and `/healthz` never match, so the tunnel answers them with 404.
- **Environment:** `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD` (set from `CF_APPS_AUD`), `CF_ACCESS_ISSUER`, `ALLOWED_USERS` (the owners), `PUBLIC_ORIGIN` (set from `APPS_ORIGIN`), `OWNER_ACCESS_AUD` (set from `CF_LOLLO_AUD`), `OWNER_ORIGIN` (set from `LOLLO_ORIGIN`), `NOTIFY_TOKEN` (set from `NOTIFY_TOKEN_MINI_APPS`), `TZ`.
- **Notifications:** a sender to [lollo-notifications](../notifications/README.md), with its own token (`NOTIFY_SOURCES`), links under `/mini-apps/` and tags `mini-apps-`. Its one outbound connection.
- **Storage:** the named volume `mini-apps-data` at `/data`, no host path. `backup` copies it and `restore` puts it back; `remove` deletes it with the stack.
- **Agents:** `lolloctl mcp` registers `{"name": "mini-apps", "transport": "http", "url": "http://lollo-mini-apps:8000/mcp"}` (the `mini-apps` group of [lib/mcp-servers.mjs](../lib/mcp-servers.mjs)); `lolloctl skills` installs [mini-apps](../agent-skills/mini-apps/SKILL.md). `/mcp` accepts only the host `lollo-mini-apps` and no `Origin`. The service is on `agents` and in the app-server's `NO_PROXY`.
- **`check_stack`:** `check_mini_apps`, and `mini-apps-data` mounted by nothing else whatever the profiles. Every `check_stack` rule: [CONTRIBUTING.md](../CONTRIBUTING.md#what-check_stack-enforces).
- **The landing page** links to `/mini-apps/`, the owners' pages, when the profile is on, as to every lollo page.

## Rules
The guarantees and limits people see are in [docs/mini-apps.md](../docs/mini-apps.md#security-model); these are the rules that keep them.

### Apps never run on Lettuce's host or the lollo host
The lollo pages accept form posts from their own origin ([lollo-common](../lollo-common/README.md#the-lollo-pages-refuse-same-origin-script)), so a script there could post the vault's or the browser's forms with the person's Access cookie. Apps run only on the apps host, behind their own Access application. The apps listener (8000) accepts only `CF_APPS_AUD` and the apps origin; every other lollo service keeps refusing that audience (`check_lollo_audience`), and `check_mini_apps` refuses an apps audience equal to the lollo's or Lettuce's. A token from the apps host opens nothing else.

### Owners manage on the lollo host, apps run on the apps host
Anyone with an email address can sign in to the apps host, so the owners' forms (publish, share, remove a person's entries, restore, delete, export, the access requests) are not there: they are on the owner listener (8001), under `/mini-apps/` on the lollo host, behind the stack's own Access policy. It is a lollo page like the others: it accepts only `OWNER_ACCESS_AUD` (the lollo's, `CF_LOLLO_AUD`), `OWNER_ORIGIN` (`LOLLO_ORIGIN`) and `ALLOWED_USERS` (`check_lollo_audience` holds it, and `Settings` refuses the apps audience or origin there), checks Fetch Metadata and CSRF, sets COOP and serves no script. It serves no app document, shell or API, so no agent-written code runs on the lollo host. Each listener is its own Starlette app with its own `Authenticator`: never add a route to one that the other's token could reach.

### Each app runs in an opaque-origin sandbox, framed by our shell
The document is served with `sandbox allow-scripts allow-forms` and never `allow-same-origin`, `allow-popups`, `allow-top-navigation*`, `allow-modals` or `allow-downloads`; the shell's iframe carries the same sandbox. The document is served only to a frame request from the shell (`Sec-Fetch-Dest: iframe`, same origin); a direct visit is sent to the shell. Never relax the sandbox or serve the document another way: same-origin rights would give agent-written code the person's session on this host.

### The shell is the app's only channel
`shell.js` answers messages only from its own frame's window (the origin says `"null"` and proves nothing), only for `whoami`, `list`, `get`, `put` and `delete`, with only their arguments, and makes the call itself. The JSON API admits only same-origin fetches (`check_fetch` `FETCH`), the apps origin and the form token in `x-lollo-csrf`, which only the shell's page carries. A new SDK call is a new entry in `CALLS`, `run_call` and the skill, and a review of what it lets an app read. The SDK's error banner is drawn inside the app's frame and adds no call: the shell shows nothing an app sends about its errors, since text the shell shows reads as ours, and an app's could imitate a sign-in prompt.

### Libraries are inlined, pinned and checked
A sandboxed document's own requests are cross-site, so they carry no Access cookie: an app cannot load a file from this host, and its policy allows no host at all. The service inlines the SDK and the libraries a version names. They are downloaded at build only, pinned by version and by the npm registry's SHA-512, and moved by Renovate with `scripts/renovate-post-upgrade.sh mini-apps-libs`. A library must run without `eval` (the policy has no `'unsafe-eval'`), and `Libraries` refuses to start with one that holds `</script` or `<!--`.

### App documents reach the browser as built
The document is sent with `Cache-Control: no-store, no-transform`. Without `no-transform`, Cloudflare's Email Address Obfuscation, on by default for many zones, replaces every email address in an app's markup with `[email protected]` and adds a script to restore it, which the document's policy blocks. The header covers every app, saved ones too, and the agent could not see the problem. The lollo pages, and our own pages here, use Cloudflare's `email_off` comments instead ([lollo-common](../lollo-common/README.md#addresses-reach-the-page-as-written)); an app is a whole file an agent wrote, which may have no `<body>` or hold the closing comment itself, so never wrap or edit it for this.

The cost is that Cloudflare does not compress a `no-transform` response either. A small page measured on 2026-12-16 (Chart.js 4.6.3), in kB, sent and as gzip would make it: with no library 8 and 3, with `chart` 230 and 78, with both libraries 243 and 83. If that proves too slow, compress in the service; don't drop the header. Test: `test_the_document_is_served_as_built`.

### Never claim "no network"
The policy blocks connections, form targets, workers and other frames, but no browser policy stops two channels: WebRTC, and the app navigating its own frame to another address with data in it. The shell closes a frame that loads a second time and stops answering it; that limits, not prevents. For the count to hold, the page's frame has no `src`: `shell.js` loads the document into a copy of it only once it listens for its loads. The guide names both. What an app can leak is its own data and what the person types into it.

### Agents write code, never touch data or control
The MCP tools create apps, save versions and read code and version lists. No tool returns records, counts, collection names, grants, snapshots or access requests, and none publishes, restores, shares, deletes, removes a person's entries or answers a request: data shared people write would otherwise reach the model, and control would let an injected agent widen access. Results give the agent the app's URL, its page's URL on the lollo host (`manage_url`) and whether the version is live or a draft. An agent's name is shown as its claim. Results also carry `warnings` (`lint.py`), sentences about code that cannot work in the sandbox: they never refuse a save, since a text check has false positives, and they are never stored, shown on a page or logged, since they describe agent-written code.

### An `each` record changes only by its author
An app keeps data in three scopes, and the person's role decides what they may write (`service._writable`):

| Scope | Whose records | Who reads | Who writes |
|---|---|---|---|
| `shared` | one set for the app | everyone with access | editors and owners |
| `mine` | each person's | only that person | that person, whatever their role |
| `each` | each person's | everyone with access | that person, whatever their role |

`each` is for one answer per person (a poll, an RSVP). In `shared` every participant would have to be an editor, and an editor can change or delete everyone's answers from the browser's developer tools, whatever the app's code hides. So `put`, `get` and `delete` take the caller's email as the row's person, and only `list` reads across people (`store.records_across`): "own only" is part of the record's address, not a check a change could forget. `by`, the author, is a field of the record next to `id` and `rev`, read from the row's person. No argument sets it, and a `by` inside the value is the app's data. Never add an argument that names another person, or give the owner's SDK more than anyone else's: the owner runs agent-written code, and a bad version would then delete everyone's answers when the owner opened it.

The owner removes one person's entries on the app's page, after a confirmation that names the person and the count (`service.remove_entries`). It takes no snapshot, and older snapshots keep the entries they hold, so a restore can bring them back; the confirmation says both. Revoking a grant keeps the entries. One person's `each` records are limited per app to `MAX_EACH_PER_PERSON` in size and `MAX_EACH_RECORDS` in number, on top of the app's limit, since any viewer writes them; the number is limited because previews, migrations, snapshots and exports load every record, however small. For the same reason a `list` past `MAX_LIST` takes each person's first records before anyone's later ones: many small records from one person never push the others' off it. A migration doesn't check the per-person limit, or one viewer near it could stop the owner from publishing; a person it takes past the limit can still shorten or delete entries. A step that an `each` record stops is refused naming its author, to the owner only (`service._why`), since any viewer could block a draft that way; the agent's answer never names anyone, and the owner is not told whose `mine` it was.

Known limit: `mine` has no per-person limit, so a person with access can fill the app's `MAX_APP_DATA_BYTES` with private data and block everyone's writes. The owner can neither see whose data it is nor remove it, short of deleting the app; revoking the grant stops more, but frees nothing. `by` shows every participant's email to everyone with access: the sharing section, the guide and the skill say so.

### Shared apps change only when the owner publishes
A save goes live at once only while the app has no grants. Once it is shared, a save is a draft only the owner sees; `publish` publishes only the newest version, so a version saved after the page was shown is never published unseen. A draft with migration steps runs on a preview copy (`shared`, every person's `each`, which the owners can read anyway, and the owners' own `mine`), thrown away on publish or the next save. A draft without steps runs on the live data with the owner's rights (`service.view` gives it the `LIVE` space): the draft holds back the code, not its writes. That is no escalation, since a published version is as untrusted, but docs never say a draft leaves the data alone.

### Migrations are data, never code
A version's steps are the closed set in `steps.py`, validated on save and described on the publish page. Going live takes a snapshot, then applies every step since the published version to `shared` and every person's `mine` and `each`, authors kept, all or nothing. Never add a step that runs code, a template or an expression from the agent. Restoring an older version keeps the data when its position matches; otherwise it snapshots today's data, puts back the latest snapshot at that position, and is refused when none is kept.

### Denied says nothing
Every app route refuses a person with neither owner rights (an address in `ALLOWED_USERS`) nor a grant, with the same answer whether or not the app exists: the no-access page names no app and its form posts to the relative `request`. Grants compare emails lower-cased and exactly.

### Requests reveal nothing and reach no agent
`POST /a/<id>/request` answers the same status, page and headers whether the app exists, the person already asked, was declined or hit a limit (tests compare the answers). The notice goes out in a background task after the answer, so the notifications service's time never shows in it; what is left is a few SQLite writes, which no network timing can tell apart. The email is always the Access token's, never the form's. Limits: 20 pending per app, 14 days pending, 30 days after a decline, one notice an hour per app (`config.py`); a notice that fails leaves the request on the page. Approving goes through `service.share`, with its grant limit. No MCP tool lists or answers requests, and logs carry the app id and the outcome, never the requester's email.

### `mini-apps-data` is this service's alone
Only `lollo-mini-apps` mounts it (`volume_users`), at `/data`; `backup` copies it read-only. Logs carry app ids and routes, never app code, record values or emails.

## Build and test
From a clone `lolloctl up` builds the image; a release pulls it. The tests need only Docker; the image build downloads the libraries:
```bash
tests/run-sidecar.sh mini-apps           # pytest in the image's test stage, then the shell's and SDK's node tests
node --test 'mini-apps/tests/*.test.mjs' # the shell's and SDK's tests on the host
tests/run.sh mini_apps                   # the CLI's checks, the apps host, routes, backup (stubbed docker)
node --test tests/mcp-servers.test.mjs   # the Mini Apps group in Settings -> MCP
```
Run the first once before you push a change to this directory, and the others for a change to what they cover ([`lollo-common/`](../lollo-common/README.md#build-and-test) says which suites cover a change there).

### Browser check
The isolation holds only in a real browser, which no CI job runs. Repeat this check after a change to the document's policy (`document.py`), the shell (`shell.js`, `shell.html`), the SDK or the libraries, and update the notes below. Run both listeners in the service's `test` image, on two hosts (cookies ignore the port, so `localhost` and `127.0.0.1`), each behind a stub Access edge: a small ASGI wrapper that turns a `CF_Authorization` cookie into the `Cf-Access-Jwt-Assertion` header, as Cloudflare does, and tokens signed with a key made for the run. Then open it in Chrome, through its DevTools protocol, with a probe app (Preact and Chart.js) that tries each way out, and a second app that navigates its own frame.

Last run: 2026-12-30, Chrome 159, headless, on localhost origins (the apps and owner listeners on two hosts), with a probe app, an app that navigates its own frame and the `mini-apps` skill's example (`examples/rsvp.html`). A row with a date of its own was not repeated then.

| Check | Result |
|---|---|
| The app's origin | `null`; its frame runs in a renderer of its own, sandbox `allow-scripts allow-forms` |
| `window.parent.document`, `window.top.location` | `SecurityError` |
| `document.cookie`, `localStorage` in the app | `SecurityError`; the shell's own script sees no cookie either (HttpOnly) |
| `window.open` | returns `null` |
| `fetch` to another site and to its own host | refused (`TypeError`, `connect-src 'none'`) |
| The SDK | `whoami`, `add`, `list`, `put`, a stale `put` refused as `conflict` with the current record, and a `mine` write all work through the shell; an unknown scope is refused, naming the three |
| Entries (`each`) | an owner and a viewer both `put` the id `me`: two records, and each `list`s both with the right `by`; `get` gives one's own; a `by` in the value changes nothing; a `put` or `delete` on the other's record, by the viewer or the owner, is refused as `conflict` and changes nothing; the viewer's `put` on `shared` is refused as `denied`; `shared` and `mine` records have no `by` |
| Libraries | Chart.js 4.6.3 draws a chart; Preact with htm renders |
| `alert`, `confirm`, `prompt` | none blocks; `confirm` returns `false`, `prompt` `null`; each shows in the banner |
| An uncaught error, an unhandled rejection, a viewer's unhandled `put` on `shared` | each shows in the banner at the bottom of the app's frame (`Error: TypeError: ...`, `Error: denied: ...`), latest 3 lines; the shell's page shows none of the app's text |
| The skill's example | an owner and a viewer both answer and see both answers, by the names typed; only the owner's page also shows each author's email; a second tab's stale save is refused as `conflict` and shows the saved answer; coming back to the tab reloads; no banner |
| **Remove entries** on the app's page | lists both people with their count; the confirmation names the viewer and the count; after it the viewer's answer is gone for everyone and the owner's stays; the apps host has no such page (404) |
| A direct visit to `/a/<id>/doc` | sent back to the shell, which frames it |
| An app that navigates its own frame | the shell removes the frame and says it left its page |
| An email address as text, and a `mailto:` link (2026-12-16, Chrome 159, the apps listener only) | the address can be selected; a click on the link opens no mail program, the shell's `frame-src` blocks it, and the shell removes the frame and says it left its page |
| A signed-in stranger | the same 403 page for a real app and for one that does not exist |
| Request access | the same "Request sent" page for both; only the real app's request reaches the owner's requests page, and the log line names the outcome, not the address (one notice, for the real app only: last seen on 2026-12-11) |
| The shell's **Manage** link | leaves the apps host for the owner listener's `/mini-apps/a/<id>`, which opens with the lollo's token and refuses an apps-host one (`invalid sign-in token`) |
| Approve on `/mini-apps/requests` | the stranger then gets the app, without a Manage link |

## Upstream seams
These are the Lettuce behaviours Mini Apps depends on (all of them are listed in [CONTRIBUTING.md](../CONTRIBUTING.md#upstream-seams)):
- The shared MCP list accepting an `http` entry of `name`, `transport` and `url`, as for News Radar; the 120 s Lettuce's MCP bridge gives a tool call (every tool answers at once).
- `node` on the app-server's `PATH` (letta-code runs on Node): it runs the skill's check before a save, `check-app.mjs`, which parses each of the app's scripts as the browser will ([agent-skills/README.md](../agent-skills/README.md#upstream-seams)).
- Nothing else: the service opens no connection to the app-server and starts no turn. Showing an app inside Lettuce's chat would need Lettuce to render MCP Apps (`ui://` resources), which it does not; that would be an upstream change.
