# Design

## Context

See proposal.md for why. What shapes the approach:

- **Today** `outlook_client.py` is the one place that knows Graph's shapes and the FOCI redemption. Tools (`mcp_tools.py`), the gate (`gate.py`), screening (`screening.py`) and the sender check (`senders.py`) read Graph's camelCase fields: `subject`, `body`, `from`, `replyTo`, `internetMessageHeaders`, `isOrganizer`, `title`, `wellknownListName`. `tokens.py` seals the session with `crypto.py` under `OUTLOOK_SECRET`.
- **`outlook-access`** (MIT) captures the first `Authorization: Bearer` header Outlook web sends to `/api/v2.0/`, `/ows/` or `/owa/` on `outlook.office.com`, `outlook.office365.com` or `outlook.cloud.microsoft`, or their `.mcas.ms` form. It listens at the context level, so it also sees requests from Outlook's service worker. It calls `https://outlook.office.com/api/v2.0` with that token, `X-AnchorMailbox: PUID:<oid>@<tid>` and the `outlook.office.com` cookies. It renews by running the browser headless on its kept profile, which works while Microsoft's persistent sign-in cookie lives, and fails when the tenant asks for the second factor again. It does not use tasks or shared mailboxes. It reads MAPI properties with `$expand=SingleValueExtendedProperties(...)`.
- **The agents' browser** (`browser/`) already solves a streamed, sandboxed Chromium: the seccomp profile, the launcher's sandbox refusals, the guard against the engine's network, the page's ticket and `Origin` checks. It weighs 1.53 GB (full Chromium, Xvnc, Node, Playwright) and runs all the time.
- **Lettuce's MCP bridge** ends a tool call after 120 s, and `HTTP_TIMEOUT_SECONDS` is 45 s.
- **`lollo-common`** is installed by ten images; changing it rebuilds them all and locks the vault once. This change leaves it alone.

## Goals / Non-Goals

**Goals:**
- `outlook_client.py` stays the one place that knows the API. Everything above it keeps its field names and behaviour.
- The sign-in browser costs nothing while idle beyond a small process, and much less disk than the agents' browser.
- The token, the cookies and what the person types stay in `lollo-outlook` and the short-lived browser.

**Non-Goals:**
- Sharing an image or a container with `lollo-browser`. The two have different owners and different ways out.
- Running `outlook-access` itself. Its TypeScript and Playwright would add Node to the sidecar; its logic is ported.
- A boundary against the host's administrator (proposal, Security).

## Decisions

### D1. The client speaks v2.0 and converts at its edge
`outlook_client.py` is rewritten for `https://outlook.office.com/api/v2.0`. Each request carries the bearer, `X-AnchorMailbox` and the cookies kept for that host, as `outlook-access` sends them. Answers have the first letter of each key lowered (`Subject` to `subject`, `EmailAddress` to `emailAddress`), and request bodies have it raised. `@odata.*` keys are left alone. So the gate, screening, senders and tools keep reading the names they read today. Where v2.0 differs in more than case, the client maps it:
- **Headers:** v2.0 has no `InternetMessageHeaders` in v1.0's form. With headers asked for, the client expands `SingleValueExtendedProperties` with `String 0x007D` (`PR_TRANSPORT_MESSAGE_HEADERS`). It unfolds the raw header block and returns it as `internetMessageHeaders`, `[{name, value}]` in the order written, so `senders.py`'s "topmost is Exchange's" still holds. A message with no such property gets no headers, which `senders.py` already reads as not verified.
- **Tasks:** v2.0's Outlook tasks (`/me/taskfolders`, `/me/tasks`) replace To Do. A task's `Subject` becomes `title`. A folder becomes `{id, displayName, wellknownListName}` with `defaultList` for `IsDefaultFolder` and `none` otherwise. Status values are mapped to To Do's (`notStarted`, `inProgress`, `completed`, `waitingOnOthers`, `deferred`). Flagged mail is a search folder in Exchange, not a task folder, so v2.0 has no list Outlook fills from mail. The gate's D9 rule stays in place for whatever the lollito run finds.
- **Shared mailboxes:** `/api/v2.0/users/<address>/...` with `X-AnchorMailbox: SMTP:<address>`, read-only as today.
- **Attachment types:** `#Microsoft.OutlookServices.FileAttachment` and the other two are mapped to Graph's names, which `screening.attachment` and the tools compare.
- **Next-page links** are followed only on the API's host, over HTTPS (spec: the token goes only to Outlook).

*Why:* the gate and the tools hold the screening rules and their tests; changing their field names would put every rule at risk for no gain. *Alternative:* v2.0's PascalCase all the way up. That touches every module and test of the screening change.

The tools' list stays as it is. A tool v2.0 can't serve answers with the API's error, as any other refusal; the lollito run says which, if any.

### D2. The session holds a captured token and the cookies
`tokens.Session` becomes: the token, its expiry, `aud`, `scp`, the account (`upn`, `oid`, `tid`), the anchor, the API host, and the cookies of Microsoft's sign-in and Outlook hosts and of the hosts the person allowed. All claims come from the JWT without checking its signature (it is Microsoft's token for Microsoft's API; the sidecar only needs to read it). The sealed file gets a new associated-data tag (`lollo-outlook-session-v2`), so a v1 file fails to open and counts as no connection (spec: an earlier connection is not used). The `connection` counter and `apply_refresh` keep their rule: tokens are stored only for the connection that asked for them.

The account's address is the JWT's `upn` or `preferred_username`. The screening store's tie to the account works as before; the same account after the upgrade keeps its trusted list and releases.

### D3. The sign-in browser: a supervisor and a headless shell
`outlook/signin/` builds `lollo-outlook-signin` from `python:3.14-slim`, the sidecar's base, so the layers are shared on disk. It adds Debian's `chromium-headless-shell` and the fonts a sign-in page needs (Liberation, Noto core, CJK). The headless shell needs no X server, GTK or VNC. If Debian's package is missing or lags, Playwright's headless shell build is used instead, pinned by version and SHA-256 for amd64 and arm64.

A small supervisor (Python, `websockets`) is PID 1's child under `tini`. It listens on port 9000 and does nothing until `lollo-outlook` connects at `/<OUTLOOK_SIGNIN_SECRET>`. Then it:
1. refuses a second connection;
2. starts Chromium with fixed options: the sandbox on, `--remote-debugging-pipe`, a fresh profile directory under `/tmp`, the proxy `http://lollo-outlook:8888` with `<-loopback>` bypass, no QUIC, WebRTC limited to proxied UDP, no extensions, and a desktop Chrome user agent, since Microsoft may refuse `HeadlessChrome`;
3. relays DevTools messages between the pipe and the WebSocket;
4. when the WebSocket closes, or after a hard cap (sign-in 10 min, renewal 50 s), kills Chromium and deletes the profile.

The launcher's refusals are ported from `browser/engine/launcher.mjs`: no argument, no environment that turns the sandbox off, and exit 3 when the sandbox fails. The container uses `browser/engine/seccomp.json` as is. It is one file for both browsers, so a change to it is reviewed once.

*Why a headless shell:* it needs no display stack, and Chromium's screencast gives frames directly. On this Mac it is 195 MB unpacked, against 359 MB for full Chromium. *Alternatives:*
- WebKitGTK: smaller, but Microsoft's sign-in supports it less well, and capturing a service worker's requests is harder.
- Firefox: about as large, and no screencast in its remote protocol.
- Sharing `lollo-browser-engine`: 1.53 GB, always running, and its way out is the agents' pipelock.

*Why a supervisor:* `lollo-outlook` cannot start containers. A supervisor that starts Chromium per connection makes "runs only while needed" a property of the connection's life.

### D4. The way out is a proxy in `lollo-outlook`
`lollo-outlook` serves an HTTP CONNECT proxy on port 8888, and the browser's only network, `outlook-signin` (internal), is shared with it alone. The proxy:
- accepts a connection only from the `outlook-signin` network. That network is detected as `browser/service/src/lollo_browser/guard.py` detects the engine's, ported, and fails closed until it is known;
- takes CONNECT to port 443 only;
- allows a host on its fixed list or on the person's list. The fixed list is Microsoft's sign-in and Outlook hosts, with their `.mcas.ms` form; it is finalized from the refused hosts the lollito run logs;
- resolves the name itself, refuses private, loopback, link-local, CGNAT and metadata addresses, and connects to the address it checked;
- logs the host and the verdict, never a path.

A refused host from the current sign-in is kept in memory for the page (spec: the person allows a company sign-in host). The allowed list is kept in its own file, `/data/signin-hosts.json`, apart from the policy, whose form rewrites `policy.json` whole. It is edited only on the page.

*Why not pipelock:* a third pipelock instance costs 256 MB and a container for a few hosts. The agents' instance must never carry the person's sign-in. *Why the proxy doesn't break "never pass the service a proxy":* the sidecar's own HTTP client still goes to Microsoft directly with `trust_env=False`. The proxy carries only the browser's TLS, which it does not open.

The same network detection guards the app: every request to `/mcp` or `/outlook/` from the `outlook-signin` network is refused (spec).

### D5. Sign-in and renewal over DevTools
`signin.py` in `lollo-outlook` drives the browser over the supervisor's WebSocket with the DevTools protocol directly: no Playwright on this side either. Both flows:
1. `Target.setAutoAttach` (flattened, waiting for the debugger) so pages, popups and service workers are attached before they run. `Network.enable` on each.
2. Watch `Network.requestWillBeSentExtraInfo`, which carries the headers as sent. The first `Authorization: Bearer` to one of `outlook-access`'s API prefixes, or their `.mcas.ms` form, is the token. Its claims must name an Outlook audience and carry `oid` and `tid`.
3. Take the cookies (`Storage.getCookies`) filtered to the kept hosts, and stop.

A **sign-in** navigates to `https://outlook.office.com/mail/` and streams (D6). It ends on the token, on the person's Cancel, or after 10 minutes. A sign-in is never navigated while Microsoft's sign-in form is on screen, as `outlook-access` learned.

A **renewal** first sets the kept cookies (`Storage.setCookies`) and refuses images, media and fonts (`Fetch`) to save memory. It then navigates to the same address in turn as `outlook-access`'s list, without a stream. It stops as soon as the URL is a Microsoft sign-in page that shows a form, or after 50 s, and then reports "sign in again" (spec). One renewal at a time: an `anyio.Lock` shared with the sign-in. A call that finds a sign-in open is answered at once (spec). The token is renewed when less than 5 minutes are left, at the call that needs it. Nothing renews in the background.

*Why lazy:* a background renewal every hour keeps Chromium running for no one, and the persistent sign-in cookie lives longer than any idle week. *Trade-off:* the first call after a quiet hour takes 10 to 30 s longer.

### D6. The stream
The page's script opens `wss://<lollo>/outlook/signin/ws?ticket=...` after fetching a single-use ticket with its form token, as `browser/` does. The checks are the lollo page's Access token, the `Origin` and the ticket. `lollo-outlook` relays:
- **out:** `Page.screencastFrame` as JPEG (quality 60, at most the viewer's size, at most 1280×900), acknowledged one at a time so a slow phone gets fewer frames, not a queue. The main frame's URL goes with each navigation.
- **in:** a closed set of JSON messages, each checked for type and range: pointer (move, down, up, with button and click count), wheel, key (`key`, `code`, modifiers), text (`Input.insertText`, at most 1,000 characters, for phone keyboards and pasting from a password manager), and viewport size (`Emulation.setDeviceMetricsOverride`). Anything else closes the stream.

A popup opened by the sign-in becomes the streamed page until it closes. File choosers are intercepted and cancelled, downloads denied (`Browser.setDownloadBehavior`), and dialogs dismissed with a note on the page. The page shows the streamed page's address above the picture, from Chromium's own report. Keys and text are never logged, and frames are never kept.

*Why not VNC:* the headless shell has no display, and VNC would bring back Xvnc, noVNC and the relay's RFB filtering. A screencast plus a closed input set is less code, and phones get a real keyboard through a hidden text field.

### D7. Wiring
- `compose/outlook.yml` adds `lollo-outlook-signin`: profile `lollo-outlook`; image `${LOLLO_IMAGE_OUTLOOK_SIGNIN:-lollo-outlook-signin:local}`; `OUTLOOK_SIGNIN_SECRET`, the proxy's address and `TZ`; network `outlook-signin` only; read-only root; `/tmp` as tmpfs; `shm_size: 256m`; `cap_drop: [ALL]`; `no-new-privileges`; seccomp as the engine's; `mem_limit: 1g`; `pids_limit: 256`; a health check that the supervisor answers. `lollo-outlook` joins `outlook-signin`, gets `OUTLOOK_SIGNIN_SECRET`, and its `mem_limit` stays 256 MB unless the tests show the stream needs more.
- `lib/common.sh`: `ensure_outlook_signin_secret` generates the secret once per stack, base64url, at least 43 characters, as `ensure_browser_secrets` does, whatever the profiles. `check_outlook` holds D3's and D4's isolation: `lollo-outlook` on exactly `agents`, `default` and `outlook-signin`; the sign-in browser hardened, on `outlook-signin` only, mounting nothing, with its seccomp file and no `--no-sandbox`; `outlook-signin` internal, with those two members only; and the secret well formed. Each refusal gets a `test_check_*` test.
- `release/images` gains `outlook-signin outlook/signin - lollo-outlook-signin`. CI's sidecar matrix runs its tests with `outlook`.
- `outlook-data` keeps its rules: only `lollo-outlook` mounts it, `backup` never copies it.

### D8. What goes
`bookmarklet.py`, the handover in `static/app.js`, `tests/bookmarklet.test.mjs` and its step in `tests/run-sidecar.sh`, `GRAPH_API_BASE`, `GRAPH_SCOPE`, the FOCI code and its tests. The design record `outlook/DESIGN.md` keeps its history, with a note at the top pointing to this change.

### D9. Tests
- **Client:** a fake v2.0 API (`httpx.MockTransport`) in PascalCase, with the transport header block, task folders, next links to another host, and 401 then renewal.
- **Session:** a v1 file reads as disconnected; no token, cookie or address readable on the volume; canaries absent from logs.
- **Sign-in and renewal:** a fake DevTools peer that plays recorded event sequences: a page request, a service worker request, an `.mcas.ms` request, a sign-in form during a renewal, a timeout, a Disconnect midway, two calls at once.
- **Stream:** each input message type in and out of range, a message after the end, the ticket, `Origin` and Access checks, one viewer at a time.
- **Proxy and guard:** each refusal (port, host, private address after resolution, a peer from `agents`), and `/mcp` refused from the sign-in network.
- **Image** (`outlook/signin/tests/run.sh`, Docker on Linux, as the engine's): the sandbox on, each refusal, no Chromium while idle, Chromium gone and the profile deleted after the connection closes, and the idle memory. A capture against a local fake Outlook over HTTPS, with a test CA trusted in the `test` stage only.
- **Stack:** `tests/run.sh` for the checks, the secret and the route; then a `lollito` run on a separate Colima VM (`tests/local-stack.md`) with a real sign-in by the person.

## Risks / Trade-offs

- **[Microsoft turns v2.0 off for this tenant]** → Outlook stops: tools answer with the API's error and the page says the API refused. No fallback, by the person's decision. The guide says so.
- **[The tenant requires a compliant or known device]** → the sign-in from the container fails, and the page shows Microsoft's message in the stream. Nothing to work around; the guide names it.
- **[Microsoft refuses the headless shell or its user agent]** → the lollito run finds it. The fallback is full Chromium in the same container, larger but still without VNC: the screencast works there too.
- **[The token's scopes lack tasks or shared mail]** → those tools fail with the API's error. The lollito run says which, and the guide lists them.
- **[The transport headers are missing or shaped otherwise]** → `senders.py` reads no verification, so strangers' flagged mail is withheld and trusted senders' too. That errs on the safe side, and the lollito run checks it.
- **[The kept cookies open more than mail]** → sealed, out of backups, deleted on Disconnect, and the guide says it plainly. An admin with both `stack.env` and the volume can still use them.
- **[Cookies alone don't renew silently]** → if MSAL also needs its local storage, the renewal fails every hour. Then the session keeps the Outlook origin's local storage too (`DOMStorage`), sealed the same way. The lollito run decides.
- **[A renewal makes a tool call slow]** → at most 50 s, within the bridge's 120 s with the 45 s API timeout. Calls in the same minute share it.
- **[The person types a password through the stream]** → it passes Cloudflare and `lollo-outlook` in memory, as the browser's take-over does. It is never logged, and the guide says so.

## Migration Plan

1. The upgrade's first `up` generates `OUTLOOK_SIGNIN_SECRET`, builds or pulls `lollo-outlook-signin`, and recreates `lollo-outlook` with its new network.
2. The sidecar finds the v1 session unreadable and shows "Sign in to Outlook". Agents' tools answer "not connected" until the person signs in. Policy and screening settings are kept.
3. Rollback: the previous release's image reads its v1 file only, which the new version deleted on its first start, so a rollback needs the bookmarklet again. The policy file is unchanged, and the old version ignores `signin-hosts.json`.

## Open Questions

- The final fixed host list for the proxy. It comes from the refused hosts logged during the lollito run.
- ~~Whether `X-AnchorMailbox: SMTP:<address>` is what v2.0 needs for a shared mailbox.~~ It works (see "Results on a real mailbox"). Whether the account's own anchor would too was not tried.

## Decisions during implementation

- **Graph's names stay inside the sidecar (1.1).** The client converts v2.0's answers to Graph's field names at its edge (keys and enumerations lowered first, `HTML`/`Text` to `html`/`text`, `#Microsoft.OutlookServices.X` to `#microsoft.graph.x`) and request bodies back. The gate, `screening.py`, `senders.py` and the tools are unchanged, so the screening's tests hold as they were. Text values (subjects, bodies, addresses) are never touched.
- **Only Outlook's own cookies go with an API call (1.1).** The request carries the cookies kept for `outlook.office.com` itself, as outlook-access sends them; Microsoft's sign-in cookies (`login.microsoftonline.com` and the rest) are used only by the sign-in browser to renew. Fewer secrets on each request, and none meant for another host.
- **Attachments are listed with `$select` (1.4).** Without it v2.0 returns every attachment's content in the list. The gate test that once checked "no `$select` with screening off" now checks "no `$expand`", which is how the transport headers are asked for.
- **Task folders keep the gate's D9 rule as it is (1.3).** v2.0's folders are `defaultList` or `none`, so with screening on a folder of the account's own shows its tasks, and only a list id the account doesn't name is answered without text. Task 1.3's "a non-default folder's tasks lose their titles" is read as "a folder this account does not name", which is what D1 and D9 say; flagged mail is not a v2.0 task folder.
- **Renewal is the client's call, by connection number (1.1, 2.1).** `OutlookClient.use_renewer` takes the sign-in browser's renewal (task 4.3); the client asks for it when less than 5 minutes are left or on a 401, then uses the session only if the connection is still the one it started with. `SessionStore.apply_renewal` refuses a renewal for an older connection, and one that came back as another `oid`/`tid`. Without a renewer, a token near its end is "sign in again".
- **The account is read from `upn`, then `preferred_username`, `unique_name`, `email` (2.1).** A token with no address, no `oid`/`tid`, an audience other than Outlook's, or already expired is refused.
- **The bookmarklet and the `/outlook/connect` route went with group 1** rather than 5.2, because `Service.connect` changed shape; the page's sign-in replaces them in 5.2.
- **Debian's headless shell, without Mesa (3.1).** Debian 13's `chromium-headless-shell` (from trixie-security, so it follows Chromium's security releases) installs Mesa's Gallium drivers, LLVM and Z3 through `libgbm1`: about 180 MB the shell never loads, since it renders with SwiftShader. They are purged with `--force-depends`, with Vulkan's validation layer, and the build checks that `ldd` still finds every library Chromium links. The image is 540 MB on arm64 and 508 MB on amd64 (737 MB before). Playwright's build was not needed. Because apt refuses to work beside the purged packages, the `test` stage installs `certutil` with `apt-get download` and `dpkg -i`.
- **The supervisor spawns Chromium with `posix_spawn` (3.2).** DevTools' pipe must be on fds 3 and 4; `posix_spawn`'s file actions put it there without a shell or a `preexec_fn`, and in a process group of its own, which the supervisor kills whole. Chromium gets only `HOME`, `PATH`, `LANG` and `TZ`: never the secret. Its output is kept in memory (200 lines) only to tell a sandbox failure, and only those lines are printed.
- **The cap is chosen per connection, from two values (3.2).** `lollo-outlook` says `?for=signin` (600 s) or `?for=renew` (50 s); anything else gets the renewal's. The supervisor enforces it, so a client that never closes cannot keep Chromium running.
- **The sandbox is checked from `/proc` (3.2).** The headless shell has no `chrome://sandbox` page, so the test reads each renderer's `/proc/<pid>/status`: seccomp mode 2, no new privileges, no capabilities, and a PID namespace of its own. Chromium rewrites its process title, so its arguments are matched as one string.
- **A request with an `Origin` is refused (3.2).** `lollo-outlook` sends none; a page could only reach the port through the proxy, which refuses it, and this is a second check.
- **The user agent is a desktop Chrome's (3.2).** The supervisor reads Chromium's version from a first run at start and passes `--user-agent` with `X11; Linux x86_64` and that major version, as Chrome's reduced user agent reads on Linux. `signin.py` sets the matching client hints, which the flag does not change.
- **A renewal's time is given back by the gate (4.3).** A renewal (at most 50 s in all: opening the browser, setting cookies and 35 s to see a token), then a list's API call (45 s) and the gate's list wait (60 s) would pass the bridge's 120 s. The client adds what a renewal took to a context variable of the tool call (`outlook_client.renewal_seconds`), and the gate's read and list waits are shortened by it, so a call stays within 50 + 45 + the rest of the gate's wait. Items not judged in time stay `pending`, as before.
- **The proxy's fixed list is by domain (4.1).** It allows Microsoft's sign-in domains (`microsoftonline.com`, `msauth.net`, `msftauth.net` and their image hosts, `login.live.com`, `login.microsoft.com`, `microsoftazuread-sso.com`) and Outlook's (`office.com`, `office365.com`, `office.net`, `cloud.microsoft`, `static.microsoft`, `mcas.ms`), each with every name under it. Those are wider than Outlook needs; the lollito run (8.2) narrows the list from the hosts a real sign-in uses. A name is refused if any of its addresses is not public, not only the one used, so a name that mixes public and private answers can't be rebound.
- **The cookies kept are Microsoft's and the allowed hosts' (4.2).** The session keeps the cookies of outlook-access's domains (`office.com`, `cloud.microsoft`, `microsoftonline.com` and their Outlook hosts) and of the hosts the person allowed, so a company's own sign-in can be renewed too. A tracker's cookie is dropped.
- **A sign-in walks outlook-access's addresses (4.2).** It opens `outlook.office.com/mail/` first, then the `.mcas.ms` forms and `outlook.cloud.microsoft`, moving on only when no token came and no sign-in form is on screen; after the list, it waits on the open page until its cap.
- **"Sign in" waits for a renewal; a renewal never waits for a sign-in (4.3).** The page's Sign in waits up to a minute for a renewal under way, as the spec says. A tool call that needs a renewal while the person signs in is answered at once with "the person is signing in". A sign-in's cleanup runs in a done-callback, so a sign-in cancelled before it started still closes the browser and frees the lock.
- **Disconnect ends what is under way (2.2).** `Service.disconnect` is now async: it cancels a sign-in or renewal, then deletes the session. A tool call waiting on a cancelled renewal gets "not connected", never a renewed token.
- **The stream follows the browser's live view (5.1).** A single-use ticket (60 s, bound to the person's address) is fetched with the form token, and the WebSocket needs the lollo's Access JWT, the page's exact Origin and that ticket; Fetch Metadata, when a browser sends it, must say a same-origin WebSocket. One viewer at a time: a second ticket is refused while one is open. Frames go out one at a time (`Page.screencastFrameAck` after each is sent, a queue of two), so a slow phone gets fewer frames, not a backlog. The address goes out as text whenever it changes, with a note when a dialog was dismissed or a file chooser cancelled.
- **The closed input set (5.1).** Pointer (move, down, up; left, middle, right; up to three clicks), wheel (±2000), key (the printable characters and fourteen named keys: Enter, Tab, Backspace, Delete, Escape, the arrows, Home, End, PageUp, PageDown, space), text (1–1,000 printable characters, no line breaks) and viewport (320–1280 by 320–900). Coordinates are checked against the current viewport. Anything else, a binary frame or a message over 4 KiB closes the stream; the sign-in itself goes on and the page can show it again. Input reaches only a sign-in, never a renewal, and nothing after the sign-in ended. Function keys and shortcuts other than Ctrl/Meta with a character (sent as `rawKeyDown`, so Ctrl+V, Ctrl+A act) are left out: a sign-in needs none.
- **Esc leaves the picture (5.2).** The canvas takes the keyboard while focused, so Tab would never leave it; Escape moves the focus to the text field instead of reaching the page. A sign-in form needs no Escape.
- **A text field for phones and password managers (5.2).** A canvas opens no phone keyboard and takes no paste from a password manager's autofill, so a visible "Type here" field sends what is typed or pasted as text, and Enter or Backspace on an empty field as keys. Paste on the canvas sends the clipboard's text the same way.
- **`apply` makes the Outlook secrets too (6.2).** `apply_profiles` made neither `OUTLOOK_SECRET` nor the new secret before `check_stack`, so an `apply` turning `lollo-outlook` on for an older stack would have failed its check; it now calls both helpers, as `up` and `profiles` do.
- **The sign-in image's tests run with Outlook's (6.3).** `tests/run-sidecar.sh outlook` with no arguments also runs `outlook/signin/tests/run.sh`, as the browser's runs its engine's, so CI's existing `sidecar (outlook)` job covers the image and `ci-passed` needs no new job. `outlook/.dockerignore` leaves `signin/` out of the Outlook image's context, so a change there does not rebuild `lollo-outlook` or change its content tag.
- **The diagrams are built after the commit (6.4, 7.1).** Archify checks each source reference against `meta.repository.revision`, a commit that must hold the files; none of this change is committed. The three candidates (`outlook-architecture`, `outlook-flow`, `lollo-rozzo-overview`) are updated and pass every gate, the browser's included, against a throwaway snapshot of the working tree; their HTML and SVG are regenerated once the change is committed, with that commit as the revision. The overview's were rebuilt on 2026-12-30, after the archive, with the arrow to the sign-in container moved into view and the card about Outlook naming SharePoint, Graph and Microsoft's search.
- **What the guide says when the sandbox fails (7.1).** `up` waits for the agents' browser engine and fails on a sandbox error (`start_browser_engine`); it does not do so for the sign-in browser, which only exits 3 and restarts. The guide says what happens instead: the container stops, its log says why, and the page's Sign in answers that the sign-in browser isn't running. Having `up` wait for it too is left as an outstanding question, not done unasked.
- **Whatever the profiles, nothing else reaches the sign-in network (6.2).** As for the browser, `check_stack` refuses, with or without `lollo-outlook`, a service that joins `outlook-signin` (by its key or its name) or shares the network namespace of `lollo-outlook` or `lollo-outlook-signin`; `check_outlook` keeps its own members check as a second line. CONTRIBUTING's table has the row.
- **After the code review (2026-12-18).** Seven findings, all confirmed against the code and fixed, each with a test:
  - *The guard while the browser is down.* Docker's DNS has no name for a container that is not running, so the network could not be detected and the app answered 503 to the page and to `/mcp`. While the name does not resolve, the network has no member but `lollo-outlook` (`check_stack`), so the app now serves; it still answers 503 when the name resolves but the network can't be worked out. The proxy still serves no one until it knows the network.
  - *A sign-in right after another.* The supervisor answers the client's close before it has stopped Chromium (up to 10 s), and answers 409 meanwhile; `Browser.open` now retries a 409 for 15 s and then says "busy", never "not running".
  - *A renewal that could not run.* During the person's sign-in, or with the browser busy or down, a token near its end failed every call although it still worked. Now the current token is used while it has at least 30 s left. A renewal Microsoft refused (`SignInAgain`: it asked for the person; until 2026-12-27 also one that found no token within its cap, see below) still answers "sign in again", as the spec says, and is remembered for that connection, so later calls answer at once instead of spending up to 50 s each, and the page shows the message until the person signs in.
  - *Pasted text.* A line break or tab in a `text` message closed the stream; they are now dropped on both sides, never typed.
  - *A company's sign-in site.* A sign-in moved to the next Outlook address 8 s after a page showed no sign-in form, which could break an identity provider's second factor. It now never navigates away from a page that is neither Outlook's nor Microsoft's sign-in; when that page's host was refused by the proxy (an error page is known by its `unreachableUrl`), the sign-in ends naming the host and saying to allow it, instead of waiting out its 10 minutes.
  - *IPv6 first.* The proxy connected only to the first address in string order, often an IPv6 one, which a Compose network can't route; it now tries IPv4 addresses first, then each in turn.
  - *A false sandbox failure.* After each connection the supervisor exited 3 when any kept line matched, and the pattern's bare `zygote` matched harmless warnings; it now does so only when Chromium never answered, and matches only a fatal zygote line. The image test still sees Docker's default seccomp profile exit 3.
- **A renewal that ran out of time is tried again after 5 minutes (2026-12-27).** It counted as a refusal, so an outage of a minute at the wrong moment left agents without Outlook until the person signed in, although the kept sign-in still worked.
  - Only a sign-in page or a company's sign-in site counts as a refusal now. A renewal that reaches either of its caps (35 s for a token, 50 s in all) raises `LostAccess`: the token serves while it has 30 s left, and no call starts another renewal for `RENEW_RETRY_SECONDS`. So calls still don't spend up to 50 s each.
  - The spec stays as it is: the tool and the page still say that the person can sign in again, and add that it is tried again.
  - Rejected: trying again at every call, which would make each one wait during an outage.

- **Two requirements name Teams (2026-12-29).** `teams-read-only` was archived before this change, so what it widens is written here: Outlook's token also goes to Microsoft's search, for a search of Teams chats, and the browser also reaches Microsoft Graph while Teams is connected. The rules for Teams' own token are in `outlook/teams-connection`.

## Results on a real mailbox (task 8.2)

Done on a stack that runs a dev build, not on `lollito`: the streamed sign-in is that build's only way to connect.

- **The tools work against the real API** (the person's report, 2026-12-27, from an agent's run on test items):
  - tasks: list the lists, create, read, change, complete and delete;
  - calendar: create, read, change and delete an event without attendees, and find free time;
  - mail: create and send a draft, find and read it, flag, set a category, mark unread, reply and forward drafts, and move;
  - a shared mailbox: list folders and messages, search and read.
- **Checked earlier on such a build:** mail lists, ranges, search and their pages, and attachments (`outlook-mail-cursor-paging`, `outlook-list-messages-date-range`), and event reminders (`outlook-event-reminders`).
- **Not tried:** `respond_to_invite`, and events with attendees.
- **Still open:** the transport headers and the sender check, the refused hosts and the proxy's fixed list, a renewal after the token's expiry, a renewal with a cookie removed, and the idle memory.
