# outlook

The Outlook sidecar: one Outlook mailbox (mail, calendar, tasks, and read-only shared mailboxes) for a stack's agents, under a policy the person sets on a page. It is Python (MCP SDK 2.x, Starlette, httpx, cryptography), runs as the `lollo-outlook` service behind the `lollo-outlook` profile, serves its page at `/outlook/` on the stack's lollo host, and gives agents MCP tools at `http://lollo-outlook:8000/mcp`. It calls Outlook REST v2.0 (`outlook.office.com/api/v2.0`) with the token Outlook on the web itself uses, taken when the person signs in on the page in a browser that runs beside it, `lollo-outlook-signin` ([signin/](signin/README.md)), and renewed there without them; so it needs no app registration. Microsoft retired v2.0 in 2024 and it still answers; when it stops, Outlook stops. For users and admins (using it, running it, the security model): [docs/outlook.md](../docs/outlook.md); the design record is [DESIGN.md](DESIGN.md).

![The Outlook sidecar's containers, trust boundaries and requests](../docs/diagrams/outlook-architecture.svg)

An interactive version, [outlook-architecture.html](../docs/diagrams/outlook-architecture.html), opens in a browser from a clone of this repo.

## Files
| Path | What it does |
|---|---|
| `Dockerfile` | `base` installs `lollo-common` from its build context, then this package; `test` adds pytest and `tests/`; the final stage runs as the fixed non-root user 10001, which owns `/data` |
| `pyproject.toml` | The package and its pinned dependencies |
| `src/lollo_outlook/__main__.py` | Entry point: reads the settings, builds the app, runs uvicorn on port 8000 |
| `src/lollo_outlook/config.py` | `PREFIX` (`/outlook`), the API's base URL, the sign-in browser's address, the limits (`HTTP_TIMEOUT_SECONDS`, `MAX_MESSAGES`, ...) and `Settings` from the environment |
| `src/lollo_outlook/app.py` | `/mcp` (the agents' endpoint), the page under `/outlook/` (sign in, the stream, sign-in hosts, disconnect, policy, screening), `/healthz`, all behind `guard.py` |
| `src/lollo_outlook/levels.py` | The policy model: services (`mail`, `calendar`, `tasks`) and their cumulative levels, `Policy.permits`, `calendar_allows_attendees` (what makes `self-events` refuse invitations), shared-mailbox membership, a lenient `parse_policy` and a strict `apply_update` |
| `src/lollo_outlook/recipients.py` | The allowed-recipients guard: a bare address or `@domain`, exact or domain match, the account's own address always allowed, empty meaning unrestricted; it fails closed |
| `src/lollo_outlook/tokens.py` | The connected session: `session_from_capture` reads a captured token's claims (unchecked: it is Microsoft's token for Microsoft's API) and keeps the cookies; `SessionStore` seals it with `crypto.py`, holds it in memory, and stores a renewal only for the connection that asked (`apply_renewal`) |
| `src/lollo_outlook/crypto.py` | AES-256-GCM, the key derived with scrypt from `OUTLOOK_SECRET` and a per-volume salt kept beside the file |
| `src/lollo_outlook/outlook_client.py` | The Outlook REST v2.0 client: the token, `X-AnchorMailbox` and Outlook's cookies on each request, answers converted to Graph's field names at its edge (so the rest reads as before), the transport headers from `String 0x007D`, Outlook tasks under To Do's names; next links only on the API's host; `trust_env=False`, so the token never goes through a proxy. Parts ported from outlook-access (MIT, `NOTICE-outlook-access.txt`) |
| `src/lollo_outlook/signin.py` | Sign-in and renewal over the DevTools protocol, through `lollo-outlook-signin`: attaches to every page and worker, takes the first bearer sent to Outlook's API and the Microsoft cookies; never navigates while a sign-in form shows; a renewal stops at a sign-in form and ends within 50 s; one at a time |
| `src/lollo_outlook/stream.py` | The sign-in stream: single-use tickets, the screencast out, a closed set of inputs in (`command`) |
| `src/lollo_outlook/signinproxy.py` | The sign-in browser's only way out: CONNECT to port 443 of an allowed host, names resolved here and private addresses refused, for the `outlook-signin` network only |
| `src/lollo_outlook/signinhosts.py` | The hosts it may reach: Microsoft's fixed list, the person's (`/data/signin-hosts.json`), and the ones refused in the current sign-in |
| `src/lollo_outlook/guard.py` | Detects the `outlook-signin` network; the app answers nothing from it |
| `src/lollo_outlook/service.py` | What the app and the tools share: the session store, the policy (persisted to `/data/policy.json`), the client, the sign-in, its proxy and hosts, and screening's store, client and gate |
| `src/lollo_outlook/screening.py` | From a message, event or task (in Graph's field names, as the client gives them) to the text an agent may have: the mail screen's request for it (`message_request`, `event_request`, `task_request`), and what a reader would see of that request (`readable`, with `lollo_common.mailtext`) |
| `src/lollo_outlook/gate.py` | `Gate`, the one way from an Outlook item to what an agent may have: with screening on it asks the mail screen, withholds a stranger's flagged item, keeps what it decided by content (`content_key`), and queues a list's checks (`SCREEN_AT_ONCE`, `LIST_WAIT_SECONDS`, `MAX_WAITING`) |
| `src/lollo_outlook/senders.py` | Who sent a message, from Exchange's own headers (`is_verified`), and who is trusted (`is_trusted`: the account itself, or an exact address of the person's list) |
| `src/lollo_outlook/screenstore.py` | `ScreenStore`, `/data/screening.db`: the switch, the trusted list, verdicts, withheld items, releases and the unscreened count, with their limits; never a message's text |
| `src/lollo_outlook/paging.py` | `PageStore`: Outlook's links to the next page of a mail list or search, each under a random cursor, in memory for an hour and at most 200 of them; emptied when the person signs in or disconnects or switches screening |
| `src/lollo_outlook/mcp_tools.py` | The tools. Each checks the policy when it runs (`require`), shared-mailbox reads (`shared`), and sends and invitations against the allowed recipients (`check_recipients`). Mail, event and task text comes through `gate.py` and carries the untrusted-content note |
| `src/lollo_outlook/freebusy.py` | The free/busy gap maths behind `find_free_time` |
| `src/lollo_outlook/logs.py`, `icons.py` | Logging to stdout (scrubs the tokens as a backstop), and the app icons drawn as PNG |
| `src/lollo_outlook/templates/`, `static/` | The page (Jinja), its stylesheet, and `app.js`, the stream's client: the canvas, pointer, wheel, keys, and a text field for phones and pasting |
| `signin/` | The sign-in browser's image, `lollo-outlook-signin` ([signin/README.md](signin/README.md)) |
| `tests/` | pytest: the text agents get, going through mail page by page, the size of a full page, the gate, the sender check, the store, the page's screening section, the policy model, the allowed recipients, free/busy, the session and its seal, the client against a fake v2.0 API, sign-in and renewal against a fake DevTools peer, the stream, the proxy and guard, and the tools through the real app |

## How it plugs in
- **Overlay:** [compose/outlook.yml](../compose/outlook.yml) defines `lollo-outlook` (image `${LOLLO_IMAGE_OUTLOOK:-lollo-outlook:local}`, built from this directory with the `lollo-common` build context from a clone, published for a release: `release/images`): read-only root, `/tmp` as tmpfs, `cap_drop: [ALL]`, `no-new-privileges`, 256 MB, no ports, on the stack's default network (Microsoft, directly), the internal `agents` network (`compose/networks.yml`, where the app-server reaches it) and the internal `outlook-signin` network, which it shares with `lollo-outlook-signin` alone.
- **The sign-in browser:** `lollo-outlook-signin` ([signin/](signin/README.md)), under the same profile, on `outlook-signin` only. `lollo-outlook` drives it at `ws://lollo-outlook-signin:9000/<OUTLOOK_SIGNIN_SECRET>` and is its proxy on port 8888 (`signinproxy.py`).
- **Mounts:** only its named volume `outlook-data` at `/data`: the sealed session (token and cookies), its salt, the policy, the allowed sign-in hosts (`signin-hosts.json`) and `screening.db`. No host path.
- **Environment:** `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD` (set from `CF_LOLLO_AUD`), `CF_ACCESS_ISSUER` (empty, as in every stack today: `https://<team>.cloudflareaccess.com`, as the other lollo services), `ALLOWED_USERS`, `PUBLIC_ORIGIN` (set from `LOLLO_ORIGIN`), `OUTLOOK_SECRET`, `OUTLOOK_SIGNIN_SECRET`, `SCREEN_TOKEN` (from `SCREEN_TOKEN_OUTLOOK`), `SCREEN_URL` (`http://lollo-mail-screen:8000`), `TZ`. A missing or malformed `SCREEN_TOKEN` never stops the sidecar: screening can't be turned on, and the page says to run `lolloctl up`. `ensure_outlook_secret` and `ensure_outlook_signin_secret` generate `OUTLOOK_SECRET` and `OUTLOOK_SIGNIN_SECRET` once per stack, on every `up` and `profiles` run, whatever the profiles. Without a usable `OUTLOOK_SIGNIN_SECRET` the page says to run `lolloctl up`.
- **Tunnel:** the `PROFILE_ROUTES` row in [lib/cloudflare.sh](../lib/cloudflare.sh) sends `^/outlook(/|$)` on the lollo host to `http://lollo-outlook:8000`. `/mcp` and `/healthz` are outside that prefix, so the tunnel answers them with 404.
- **Requests checked in the app:** the page goes through `lollo_common.auth` (Access JWT, Fetch Metadata, Origin and CSRF, COOP; [lollo-common](../lollo-common/README.md)). `/mcp` accepts only the host `lollo-outlook` and refuses any `Origin` (the MCP SDK's transport security), as the vault's does. Nothing from the `outlook-signin` network gets an answer (`guard.py`).
- **Settings -> MCP:** `lolloctl mcp` registers `{"name": "outlook", "transport": "http", "url": "http://lollo-outlook:8000/mcp"}` (the `outlook` group of `lib/mcp-servers.mjs`, marker `OUTLOOK_MCP_REGISTERED`); its rule is in [lib/README.md](../lib/README.md#mcp-registers-lolloctls-own-servers-once-per-stack-and-only-those).
- **The mail screen:** `lollo-mail-screen` ([mail-screen/](../mail-screen/README.md)) starts with this profile too, on the `default` network. The gate calls it through `lollo_common.screenclient`, directly, with this service's own token (`check_screen_secrets`, `check_mail_screen`).
- **Pipelock:** `lollo-outlook` is in the app-server's `NO_PROXY`, so agents' calls to it never pass pipelock, and the service itself calls Microsoft directly.
- **`check_stack`:** with the profile, `check_outlook` (hardened, exactly the `default`, `agents` and `outlook-signin` networks, its own volume as its one mount, an `OUTLOOK_SECRET` of at least 32 characters, and the sign-in browser's isolation); whatever the profiles, `outlook-data` mounted only by `lollo-outlook` and no `volumes_from` reaching it; `check_lollo_audience`; with pipelock, `NO_PROXY` listing `lollo-outlook` and `lollo-outlook` allowed on `agents`. The details are under [Rules](#rules); every `check_stack` rule: [CONTRIBUTING.md](../CONTRIBUTING.md#what-check_stack-enforces).

## Rules
The guarantees and limits people see are in [docs/outlook.md](../docs/outlook.md#security-model); these are the rules that keep them.

### The policy is enforced in the sidecar, at execution
Agents reach `/mcp` over the `agents` network, so the tool list is not the control: every tool checks the stored policy when it runs (the level per service, the allowed recipients, `self-events` refusing attendees, shared mailboxes read-only). An agent calling the endpoint directly gains nothing a lower level would not give it. Never add a tool that changes the policy, the allowed recipients or the shared mailboxes, or that returns the token: those are set only on the page, under the lollo's own Access application (`check_lollo_audience`), which agents cannot forge.
- An id an agent gives is one segment of a path: `_id` (`outlook_client.py`) refuses anything but Outlook's URL-safe characters before a request, since `../messages/x` as an event's id would reach mail under the calendar's level. Every path is built with it.
- The allowed recipients cover everyone Outlook would write to: an event's present attendees before it is changed or deleted, too. A recipient Outlook gives no address for counts as not on the list, and so does text that is not one bare address.

`tests/test_enforcement.py`, `tests/test_recipients.py`.

### Agents get only text a reader would see
Every subject, location and text a tool returns comes through `gate.py` from `screening.py`'s `readable`, never from the API's fields: it leaves out what the sender hid (styling, comments, the title, Outlook-only text, code, images' descriptions) and the characters a reader can't see, and keeps within the limits of the mail screen's judge (12,000 characters a part, 32,000 in all; a longer part keeps its start and its end). Never return `bodyPreview`: Microsoft makes it from the whole body. Names and addresses go through `one_line`. The text is read from the `ScreenRequest`, after its bodies were cut, so agents never get text past what the screen would be sent. It is detection by rules, not a browser: text hidden in a way the reader doesn't know still comes through ([lollo-common](../lollo-common/README.md#files)). `tests/test_readable_text.py`, `tests/test_screening.py`.

### Screening decides before a tool answers
With the person's switch on, every tool that returns a subject, text, attachment or attachment name, or makes a draft that quotes a message, goes through the gate first; `test_no_tool_reads_third_party_text_itself` fails for a tool that reads the API's fields. What a verdict gives is `reading` in `lollo_common.mailscreen`, never decided here: a stranger's `suspect` or `high` item is withheld, a trusted sender's is delivered with the codes, and no verdict means `unscreened`, which delivers.
- A withheld answer holds the id, the sender's address, the level, the codes and the page's address: never a word of the subject or text.
- Only the page changes the switch, the trusted list or a release. Never add a tool that does, or that shows the trusted list.
- A sender is verified only by Exchange's own headers, read strictly (`senders.py`); anything missing, doubled or odd is not verified. A message whose sender can't be read is withheld, since the screen can't check a sender it isn't told of. A reply-to address that can't be read counts as one at another domain (`read_reply_to`), for the same reason. An invitation's organizer is never trusted.
- A failed check takes nothing back: an item on the withheld list stays withheld until the person releases it, or a complete verdict finds it clean.
- Turning the switch off (`Service.set_screening`) or disconnecting ends what is queued: nothing more goes to the model.
- Verdicts and releases are kept by content, never by message id alone: Outlook's ids change on a move.
- A list says `pending` for what isn't judged in time, never `unscreened`, so a long list is no way round the screen.
- The logs hold the start of a key, levels and codes. `screening.db` holds a withheld item's sender and subject, for the person, and never a message's text.
- It is detection, never a boundary: no level, recipient rule or other check relaxes because of a verdict.

`tests/test_gate.py`, `tests/test_senders.py`, `tests/test_screenstore.py`, `tests/test_page.py`.

### A cursor is a random id, and Outlook's link stays here
Outlook's link to the next page holds the search words, the range and the mailbox. An agent gets a random id for it (`paging.py`), never the link or a part of it, and nothing an agent sends ends up in an address this service fetches.
- The link is kept in memory only, for an hour at most, and is never logged or written to disk.
- Every page passes the same checks as a first call: the mail level, the listed shared mailboxes as they are now, and screening.
- A cursor continues only its own call: another tool's, another connection's, or one from before screening was switched is refused like one never given, with one answer for all, and an argument other than the first call's is refused by name.

`tests/test_paging.py`, `tests/test_mail_paging.py`.

### The token stays in this container
The session (the bearer token and the browser's Microsoft cookies) is sealed with `OUTLOOK_SECRET`, which lives only in this service's environment, on `outlook-data`, which nothing else mounts. It is not encryption against someone who holds both the volume and the stack's environment, and the docs say so. Never log the token or a cookie or write them unsealed, never pass the service a proxy (pipelock must never see the token; the client has `trust_env=False`), and never mount `outlook-data` elsewhere. The token goes only to Outlook's API host over HTTPS: a next-page link to another host is refused. `OUTLOOK_SECRET` is never rotated by lolloctl; replacing it makes the stored session unreadable, and the person signs in again. A renewal is stored only for the connection that asked for it (`SessionStore.connection`), and only for the same account (`oid`, `tid`): the person may sign in as another account while a renewal runs. A request refused with 401 is not repeated once the connection has changed. Disconnect ends a sign-in or renewal under way, then deletes the session.

### The sign-in browser is reached only through this service
The sign-in browser's only network is `outlook-signin`, shared with this service alone, and its only way out is this service's proxy (`signinproxy.py`): CONNECT to port 443 only, to Microsoft's fixed list or a host the person allowed on the page, with the name resolved here and refused if any address is not public, then each checked address tried in turn, IPv4 first. The proxy serves only that network, and fails closed until it knows it; the app answers nothing from it (`guard.py`). While the browser's name does not resolve, it is not running and the network has no other member, so the app serves as usual: Outlook keeps working on a host where the sign-in browser can't start. When the name resolves and the network still can't be worked out, the app serves only loopback. The browser's own rules are in [signin/README.md](signin/README.md#rules). Only the page changes the allowed hosts (`/data/signin-hosts.json`, apart from the policy); never add a tool that shows or changes them, or the sign-in. `tests/test_proxy.py`.

### The stream takes only what a person does
The stream's WebSocket needs the lollo's Access token, the page's Origin and a single-use ticket fetched with the form token, and only one is open. It passes on only pointer, wheel, key and text input and a viewport size, each checked for type and range (`stream.command`); anything else closes it. Line breaks and tabs in text are dropped, never typed (a password pasted with its line break). Input reaches only a sign-in under way, never a renewal, and nothing after the sign-in ends. Downloads are denied, file choosers cancelled and dialogs dismissed. Keys, text and frames are never logged or kept. `tests/test_stream.py`.

### A renewal is lazy, short and never shown
The token is renewed at the tool call that finds less than 5 minutes left, or a 401, never in the background: the browser runs only while needed. A renewal sets the kept cookies, loads no images, media or fonts, stops at a sign-in form, and ends within 50 s; the gate's waits give that time back, so a tool call stays within the bridge's 120 s. One sign-in or renewal runs at a time; a call during a sign-in is answered at once. A renewal that could not run (a sign-in under way, the browser busy or down) leaves the current token in use while it has at least 30 s left; one Microsoft refused (it asked for the person) is remembered for that connection, so later calls say to sign in again at once and the page says so, until the person signs in. One that ran out of time is no refusal: the token serves while it has those 30 s left, no call starts another renewal for 5 minutes (`RENEW_RETRY_SECONDS`), and the next one after that tries again; until one succeeds, the page says that the renewal failed. A sign-in never navigates away from a sign-in form or a page that is not Outlook's or Microsoft's (a company's sign-in site, whose second factor may show no form), and ends, naming the host, when that site's host was refused. `tests/test_signin.py`.

### `backup` does not copy `outlook-data`
A backup should not carry a live mail credential, and signing in again is cheap. Keep it out of `lolloctl backup`.

### What `check_outlook` refuses
With the profile on, `check_outlook` refuses:
- a `lollo-outlook` service that is missing, not hardened (`check_hardened`) or with a host mount (`check_sidecar`);
- a `lollo-outlook` on networks other than exactly `default`, `agents` and `outlook-signin`, or mounting anything but `outlook-data` at `/data` (its `/tmp` tmpfs aside);
- an `OUTLOOK_SECRET` shorter than 32 characters, or an `OUTLOOK_SIGNIN_SECRET` that is missing or shorter than 43 characters;
- a `lollo-outlook-signin` that is missing, not hardened, without `browser/engine/seccomp.json`, with `--no-sandbox` anywhere, mounting anything, or on any network but `outlook-signin`;
- an `outlook-signin` network that is not internal, or has a member other than those two.

Whatever the profiles, `outlook-data` may be mounted only by `lollo-outlook`, and no `volumes_from` may name `lollo-outlook` or a service that mounts `outlook-data`; no other service may join the `outlook-signin` network or share the network namespace of `lollo-outlook` or `lollo-outlook-signin`. With `lollo-pipelock`, the app-server's `NO_PROXY` and `no_proxy` must list `lollo-outlook` (`check_pipelock`).

### Docs never claim more than is true
Outlook REST v2.0 is retired by Microsoft and unsupported; it answers today, and when it stops, Outlook stops (there is no fallback). A tenant can refuse a sign-in from a server (Conditional Access, compliant devices). The kept cookies can open other Microsoft 365 apps, and sealing them does not stop someone with both the volume and `stack.env`. The allowed-recipients list guards the account's identity, not the data an agent can read within its level. `outlook_client.py` is the one place that knows the API's shapes, and `signin.py` the one that knows how Outlook on the web sends its token; when Microsoft changes either, fix it there.

## Build and test
From a clone, `lolloctl up` builds the image; a release pulls it. The tests need only Docker:
```bash
tests/run-sidecar.sh outlook            # pytest in the image's test stage, plus the sign-in browser's image tests (signin/tests/run.sh) when no args are given
tests/run.sh outlook                    # the CLI's checks, route and MCP group for this profile
node --test tests/mcp-servers.test.mjs  # lib/mcp-servers.mjs, the outlook group included
```
Run them before changing this directory or `lollo-common/`.

The tests never use the network: Outlook's API is an `httpx.MockTransport` that answers as v2.0 does, the sign-in browser is a fake DevTools peer, Access tokens follow the vault's `make_jwt` pattern, and a canary mail body and a canary password are asserted never to reach the logs. The sign-in browser's own image tests need Docker on Linux with unprivileged user namespaces ([signin/README.md](signin/README.md#build-and-test)).

## Upstream seams
These are the Lettuce behaviours Outlook depends on (all of them are listed in [CONTRIBUTING.md](../CONTRIBUTING.md#upstream-seams)):
- The shared MCP list accepts the `http` entry of only `name`, `transport` and `url`, and `lolloctl mcp` writes it into `/root/.letta/mcp-home/.letta/settings.json`.
- `HTTP_TIMEOUT_SECONDS` stays below the 120 s Lettuce's MCP bridge gives a tool call (see `config.py`).
- Lettuce's MCP bridge passes on the first 30,000 characters of a tool's text (`MAX_TOOL_TEXT`, `bff/src/internal-tools/types.ts`) and cuts the rest, `more` and the `cursor` at the end first. So a list returns at most 30 messages, 30 events or 50 tasks and shows 3 recipients or attendees of each (`config.py`), and `tests/test_answer_size.py` holds a full page below that figure. An unusually long page can still be cut; Lettuce then tells the agent to ask for a smaller one.
