# Design

## Context

See proposal.md for why. What shapes the design:

- **Two hosts per stack today**, each behind its own Access application, both under one policy: the stack's `ALLOWED_USERS`. Every lollo service checks the token's audience (`CF_LOLLO_AUD`) and the email again (`lollo_common.auth.Authenticator`), and `check_lollo_audience` refuses a lollo service that would take another application's token.
- **The lollo pages trust form posts from their own origin** (`check_fetch`: form posts only from the same origin). A script running on `<name>-lollo.<domain>` could post the vault's or the browser's forms with the person's Access cookie. Agent-written code must never run on that origin.
- **Only `lolloctl` holds the Cloudflare API token.** A sidecar can't create hostnames, routes or Access applications, so it can't give each app a host of its own or change who Access lets in.
- **Lettuce has no seam for showing an app inside its chat** (v0.52.0: no MCP Apps `ui://` resources, no inline HTML). The agent links to the app instead.
- **No second way into an agent.** Mini Apps start no turns and call no model in this change.

## Goals / Non-Goals

**Goals:**
- Agent-written code runs where it can reach nothing but its own app's data, through a channel we control.
- Owners share apps with anyone who has a Google account, from their own page, without the operator.
- Data survives new versions, and a bad version or migration can be undone.
- One HTML file per app, simple enough for local models to write.

**Non-Goals:**
- Cutting every channel out of a browser page. The policy blocks what CSP can block, and the guide says what it can't.
- Hiding an app's code from the people it is shared with.
- Protecting an owner from an app they open themselves beyond the frame's labels: under the chosen flow the owner runs every new version first.

## Decisions

### D1. A third host with its own Access application, open to any Google sign-in
`<name>-apps.<domain>` gets an Access application (`CF_APPS_AUD`) with a policy of its own: include everyone, Google as the only identity provider. The lollo host and Lettuce's host keep the `ALLOWED_USERS` policy. The service accepts only `CF_APPS_AUD`; every other lollo service and the BFF keep refusing it, so a token from the apps host opens nothing else.

*Alternatives:* the lollo host (rejected: same-origin form posts, above); an Access list `lolloctl` keeps for invitees (rejected: sharing would wait for the operator); an operator-set circle such as one email domain, with per-app grants inside it (rejected: households use Gmail, where a domain rule means everyone).

*Consequence:* the service's grant check is the only lock on apps. It gets its own tests and `check_stack` rules (D11).

### D2. Identity and roles
The signed-in email comes from the apps token, compared lower-cased and exact (no Gmail dot or plus folding). The owner is any address in the stack's `ALLOWED_USERS`, read at each request, so `lolloctl users` changes the owner as it changes everything else. Grants are per app: an email with role `viewer` or `editor`. Anyone else who signs in sees a "no access" page that names no app.

### D3. One origin, one opaque sandbox per app
Per-app hosts would need a hostname, route and Access application per app, made by a sidecar (refused, above). Instead every app document is served with a `Content-Security-Policy` whose `sandbox` directive omits `allow-same-origin`, so the browser gives the document an opaque origin even on the apps host. The app cannot read the shell, the cookies, the other apps or the service's JSON routes.

The app document's policy:
`sandbox allow-scripts allow-forms; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; connect-src 'none'; form-action 'none'; frame-ancestors <apps-origin>; base-uri 'none'`.
No `allow-popups`, `allow-top-navigation*`, `allow-modals` or `allow-downloads`. The service serves an app document only to `Sec-Fetch-Dest: iframe` requests from its own shell (`Sec-Fetch-Site: same-origin`), never as a top-level page.

**Libraries are inlined, never loaded.** The Access cookie is `SameSite=Lax`, and a request from an opaque-origin document counts as cross-site, so the browser sends no cookie and Access would refuse any `/lib/` file the app asked for. The frame's own navigation comes from the shell, so it carries the cookie. The service therefore builds the app document itself: it inserts the SDK and the libraries the version names (`preact`, the htm standalone build of Preact with hooks, global `htmPreact`; `chart`, Chart.js's UMD build, global `Chart`) as inline scripts right after the agent's `<head>` tag, so the policy needs no host at all. Both bundles run without `eval`. They are downloaded at image build, pinned by version and by the npm registry's SHA-512, and updated by Renovate with a post-upgrade kind that reads the new integrity.

*Alternatives:* `srcdoc` (the frame inherits the shell's policy, which must then allow the app's inline script); Sandpack or Renderize (need a bundler or a CDN, against `connect-src 'none'`).

To verify early, in a browser test: that the sandbox, `connect-src 'none'` and `frame-ancestors` behave as written in an opaque-origin document.

### D4. The shell and the bridge
`/a/<app-id>/` is our page: it checks access, draws a thin frame (app name, "made by an agent", version, and "draft, not published" when the owner sees a draft), and embeds the app document. The app talks to the shell only through `postMessage`; the shell accepts a message only when `event.source` is its own frame's window (the origin is `"null"` and proves nothing), validates it against the SDK's fixed set of calls, and makes the matching JSON call itself. The shell's JSON routes follow the notifications page's rule: only the shell's own script, same origin, with the CSRF token. Text the agent wrote (app names, descriptions) is shown escaped and cleaned with `one_line`.

The `lollo` SDK (inlined, global `lollo`) is the only API the skill teaches: `store(scope).list/get/put/delete(collection, …)`, `whoami()` (email and role), and an event when the shell refreshes after the tab regains focus.

### D5. Data model
One SQLite database on `mini-apps-data`. Tables: apps, versions, grants, records, snapshots. A record is `(app, scope, person, collection, id, revision, json)`, with `person` empty for `shared` and the email for `mine`. `put` with an old revision fails with a conflict and the current record. JSON values are checked for size and depth. Limits (D10) are enforced by the service, not the SDK.

*Alternative:* one opaque blob per app (rejected: migrations could not address fields, and two writers would overwrite each other).

### D6. Versions: draft and published
Every `save_version` adds a version; nothing is ever rewritten. The app has two pointers:
- **current**: the newest version, what the owner sees;
- **published**: what everyone else sees.

While an app has no grants, saving moves both, and any migration steps run at once after a snapshot. Once it has grants, saving moves only `current`; the owner publishes on the page.

A draft with migration steps can't run on the live data, which still has the published shape. The owner sees such a draft on a **preview copy**: `shared` and the owner's own `mine`, migrated, writable, thrown away on publish or on the next save. The frame says so. A draft without steps runs on the live data.

### D7. Migration steps are data
A version may carry an ordered list of steps from a closed set: `rename_collection`, `rename_field`, `set_default` (only where missing), `map_values`, `drop_field`, `drop_collection`. The service validates them on save (names, types, a cap on count) and refuses anything else. When the version goes live it takes a snapshot, then applies the steps to `shared` and to every person's `mine` in one transaction. The publish page lists them in plain words before the button. Changes the steps can't express are handled in the app code, which reads both shapes and writes the new one; the skill says so.

*Alternatives:* migration code in the app (rejected: it runs as whoever opens the app, reaches only their own `mine` and `shared` only for editors, and is untrusted code over all the data); no migrations (rejected: code piles up, and the agent can't see which shapes exist).

### D8. Restore
Each version records its **data shape**: the count of live versions with steps before and including it. Restoring version *v* adds a new version with *v*'s code, published at once (the owner is the one approving):
- same shape as the published version: data is kept;
- different shape: the service first snapshots today's data, then puts back the snapshot taken just before the first step after *v*. The page says which date the data returns to and how many people's data changes. If that snapshot was pruned, the restore is refused and the page says why.

### D9. Agent tools
MCP at `http://lollo-mini-apps:8000/mcp`, on the `agents` network, registered with `lolloctl mcp` like News Radar's. Tools: `app_create`, `app_save_version` (HTML and optional steps), `app_get` (code and metadata of a version), `app_list`, `app_versions`. Results carry the app's URL for the agent to give the person. No tool reads records, grants or snapshots, or publishes, restores, shares or deletes. An agent's name is recorded and shown as the agent's own claim. The skill teaches the format, the SDK, the steps and that publishing is the person's.

### D10. Limits
Defaults, enforced by the service: a version file up to 384 KiB (an MCP call carries it JSON-escaped under the lollo default body cap of 1 MiB, which `/mcp` keeps: escaping at most doubles quotes, backslashes and newlines, so ordinary HTML always fits; only control characters or a client that escapes all non-ASCII could pass the cap, and that call gets a bare 413), 50 apps per stack, 20 MiB of records per app, 50 grants per app, the last 10 snapshots per app, a cap on migration steps per version. Reaching a limit fails with a message that names it.

### D11. Checks and wiring
- `compose/mini-apps.yml`: the service on `default` and `agents`, the volume, hardened like the other lollo services (read-only root, every capability dropped, memory cap).
- `check_stack` refuses: the service accepting any audience but `CF_APPS_AUD` or any origin but the apps origin; any other lollo service whose audience is `CF_APPS_AUD`; an apps host routing to anything but this service; a service that isn't a hardened sidecar, mounts anything but its volume, or joins another network.
- The service makes no outbound request: there is no fetch code, and it gets no proxy settings.
- The apps host is made the first time a stack's list gains `lollo-mini-apps` (`add`, `profiles`, `apply`), before `check_stack` runs, like the notification secrets: an Access policy of its own (include everyone), its Access application, then its DNS record, each id stored as soon as it exists. It stays when the profile goes, answered by the tunnel's 404 like the lollo host; `remove` deletes it in reverse order. `up` makes no Cloudflare call: `check_stack` refuses the profile while `CF_APPS_AUD` is empty and names the command that makes the host. `cf_app_body` stays the one definition of every Access application's settings.
- The tunnel routes `^/((a|static)/.*)?$` on the apps host to the service, so `/mcp` and `/healthz` are never reachable through it; the MCP app also accepts only the internal host name and no `Origin`. The routes are lolloctl's code, held by a test.
- The apps host joins `LOLLO_DENY_HOSTS` with the stack's other hosts, so the browser and pipelock refuse it.
- `backup` copies `mini-apps-data` read-only; `restore` puts it back.

## Risks / Trade-offs

- [The grant check is the only lock on apps] → deny by default, one code path for every route, tests for each role on each route, `check_stack` rules on audience and routes.
- [A sandboxed page can still leak what it holds through channels CSP doesn't cover: WebRTC, and navigating its own frame to another site with data in the address, which no policy or sandbox flag stops] → the app holds only its own data and what the viewer types; the shell closes a frame that loads a second time and stops answering it; the guide names both channels and never claims "no network".
- [An injected agent ships a phishing or data-wrecking version] → invitees see only what the owner published; the frame labels drafts; snapshots before every migration; restore.
- [The owner still runs every new version first] → the frame's labels; accepted.
- [Strangers can sign in and reach the shell] → they see only a "no access" page; body caps and the service's own limits; Cloudflare's rate limiting can be added by the operator.
- [Each person who signs in may count as a Cloudflare Zero Trust user] → check before release and document in `docs/cloudflare-setup.md`.
- [Deleting an app deletes everyone's `mine` in it] → the owner's delete page says how many people have data in it.
- [A pruned snapshot makes a restore impossible] → the restore page refuses with the reason; the limit is documented.

## Migration Plan

The profile is opt-in; stacks without it don't change. Turning it on with `lolloctl profiles` creates the third host, its Access application and route, and registers the MCP server; turning it off removes the container and the MCP entry as for any profile. `remove` deletes the host and application with the stack. Rollback is turning the profile off; the volume stays until the stack is removed.

## Open Questions

- How Cloudflare counts users under an "everyone with Google" policy, and the wording for operators.
- The final numbers in D10.
