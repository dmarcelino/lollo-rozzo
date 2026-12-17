# outlook

The Outlook sidecar: one Outlook mailbox (mail, calendar, tasks, and read-only shared mailboxes) for a stack's agents, under a policy the person sets on a page. It is Python (MCP SDK 2.x, Starlette, httpx, cryptography), runs as the `lollo-outlook` service behind the `lollo-outlook` profile, serves its page at `/outlook/` on the stack's lollo host, and gives agents MCP tools at `http://lollo-outlook:8000/mcp`. It calls Microsoft Graph with a token it gets by redeeming the browser's first-party refresh token (FOCI), so it needs no app registration. For users and admins (using it, running it, the security model): [docs/outlook.md](../docs/outlook.md); the design record is [DESIGN.md](DESIGN.md).

![The Outlook sidecar's containers, trust boundaries and requests](../docs/diagrams/outlook-architecture.svg)

An interactive version, [outlook-architecture.html](../docs/diagrams/outlook-architecture.html), opens in a browser from a clone of this repo.

## Files
| Path | What it does |
|---|---|
| `Dockerfile` | `base` installs `lollo-common` from its build context, then this package; `test` adds pytest and `tests/`; the final stage runs as the fixed non-root user 10001, which owns `/data` |
| `pyproject.toml` | The package and its pinned dependencies |
| `src/lollo_outlook/__main__.py` | Entry point: reads the settings, builds the app, runs uvicorn on port 8000 |
| `src/lollo_outlook/config.py` | `PREFIX` (`/outlook`), Graph's base URL and scope, the limits (`HTTP_TIMEOUT_SECONDS`, `MAX_PAGE`, ...) and `Settings` from the environment |
| `src/lollo_outlook/app.py` | `/mcp` (the agents' endpoint), the page under `/outlook/` (connect, disconnect, policy, screening), `/healthz` |
| `src/lollo_outlook/levels.py` | The policy model: services (`mail`, `calendar`, `tasks`) and their cumulative levels, `Policy.permits`, `calendar_allows_attendees` (what makes `self-events` refuse invitations), shared-mailbox membership, a lenient `parse_policy` and a strict `apply_update` |
| `src/lollo_outlook/recipients.py` | The allowed-recipients guard: a bare address or `@domain`, exact or domain match, the account's own address always allowed, empty meaning unrestricted; it fails closed |
| `src/lollo_outlook/tokens.py` | The connected session: `session_from_payload` validates the handover; `SessionStore` seals it with `crypto.py` and holds it in memory; `apply_refresh` updates it in place |
| `src/lollo_outlook/crypto.py` | AES-256-GCM, the key derived with scrypt from `OUTLOOK_SECRET` and a per-volume salt kept beside the file |
| `src/lollo_outlook/outlook_client.py` | The Microsoft Graph client and the FOCI redemption; `trust_env=False`, so the token never goes through a proxy |
| `src/lollo_outlook/service.py` | What the app and the tools share: the session store, the policy (persisted to `/data/policy.json`), the client, and screening's store, client and gate |
| `src/lollo_outlook/screening.py` | From a Graph message, event or task to the text an agent may have: the mail screen's request for it (`message_request`, `event_request`, `task_request`), and what a reader would see of that request (`readable`, with `lollo_common.mailtext`) |
| `src/lollo_outlook/gate.py` | `Gate`, the one way from a Graph item to what an agent may have: with screening on it asks the mail screen, withholds a stranger's flagged item, keeps what it decided by content (`content_key`), and queues a list's checks (`SCREEN_AT_ONCE`, `LIST_WAIT_SECONDS`, `MAX_WAITING`) |
| `src/lollo_outlook/senders.py` | Who sent a message, from Exchange's own headers (`is_verified`), and who is trusted (`is_trusted`: the account itself, or an exact address of the person's list) |
| `src/lollo_outlook/screenstore.py` | `ScreenStore`, `/data/screening.db`: the switch, the trusted list, verdicts, withheld items, releases and the unscreened count, with their limits; never a message's text |
| `src/lollo_outlook/mcp_tools.py` | The tools. Each checks the policy when it runs (`require`), shared-mailbox reads (`shared`), and sends and invitations against the allowed recipients (`check_recipients`). Mail, event and task text comes through `gate.py` and carries the untrusted-content note |
| `src/lollo_outlook/freebusy.py` | The free/busy gap maths behind `find_free_time` |
| `src/lollo_outlook/bookmarklet.py` | The connect bookmarklet, built for the stack's lollo origin |
| `src/lollo_outlook/logs.py`, `icons.py` | Logging to stdout (scrubs the tokens as a backstop), and the app icons drawn as PNG |
| `src/lollo_outlook/templates/`, `static/` | The page (Jinja), its stylesheet, and `app.js`, which reads the bookmarklet's handover from the URL fragment and posts it to `/outlook/connect` |
| `tests/` | pytest: the text agents get, the gate, the sender check, the store, the page's screening section, the policy model, the allowed recipients, free/busy, the session and its seal, the client, and the tools through the real app |

## How it plugs in
- **Overlay:** [compose/outlook.yml](../compose/outlook.yml) defines `lollo-outlook` (image `${LOLLO_IMAGE_OUTLOOK:-lollo-outlook:local}`, built from this directory with the `lollo-common` build context from a clone, published for a release: `release/images`): read-only root, `/tmp` as tmpfs, `cap_drop: [ALL]`, `no-new-privileges`, 256 MB, no ports, on the stack's default network (Microsoft, directly) and the internal `agents` network (`compose/networks.yml`, where the app-server reaches it).
- **Mounts:** only its named volume `outlook-data` at `/data`: the sealed session, its salt, the policy and `screening.db`. No host path.
- **Environment:** `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD` (set from `CF_LOLLO_AUD`), `CF_ACCESS_ISSUER` (empty, as in every stack today: `https://<team>.cloudflareaccess.com`, as the other lollo services), `ALLOWED_USERS`, `PUBLIC_ORIGIN` (set from `LOLLO_ORIGIN`), `OUTLOOK_SECRET`, `SCREEN_TOKEN` (from `SCREEN_TOKEN_OUTLOOK`), `SCREEN_URL` (`http://lollo-mail-screen:8000`), `TZ`. A missing or malformed `SCREEN_TOKEN` never stops the sidecar: screening can't be turned on, and the page says to run `lolloctl up`. `ensure_outlook_secret` generates `OUTLOOK_SECRET` once per stack, on every `up` and `profiles` run, whatever the profiles.
- **Tunnel:** the `PROFILE_ROUTES` row in [lib/cloudflare.sh](../lib/cloudflare.sh) sends `^/outlook(/|$)` on the lollo host to `http://lollo-outlook:8000`. `/mcp` and `/healthz` are outside that prefix, so the tunnel answers them with 404.
- **Requests checked in the app:** the page goes through `lollo_common.auth` (Access JWT, Fetch Metadata, Origin and CSRF, COOP; [lollo-common](../lollo-common/README.md)). `/mcp` accepts only the host `lollo-outlook` and refuses any `Origin` (the MCP SDK's transport security), as the vault's does.
- **Settings -> MCP:** `lolloctl mcp` registers `{"name": "outlook", "transport": "http", "url": "http://lollo-outlook:8000/mcp"}` (the `outlook` group of `lib/mcp-servers.mjs`, marker `OUTLOOK_MCP_REGISTERED`); its rule is in [lib/README.md](../lib/README.md#mcp-registers-lolloctls-own-servers-once-per-stack-and-only-those).
- **The mail screen:** `lollo-mail-screen` ([mail-screen/](../mail-screen/README.md)) starts with this profile too, on the `default` network. The gate calls it through `lollo_common.screenclient`, directly, with this service's own token (`check_screen_secrets`, `check_mail_screen`).
- **Pipelock:** `lollo-outlook` is in the app-server's `NO_PROXY`, so agents' calls to it never pass pipelock, and the service itself calls Microsoft directly.
- **`check_stack`:** with the profile, `check_outlook` (hardened, the `default` and `agents` networks only, its own volume as its one mount, an `OUTLOOK_SECRET` of at least 32 characters); whatever the profiles, `outlook-data` mounted only by `lollo-outlook` and no `volumes_from` reaching it; `check_lollo_audience`; with pipelock, `NO_PROXY` listing `lollo-outlook` and `lollo-outlook` allowed on `agents`. The details are under [Rules](#rules); every `check_stack` rule: [CONTRIBUTING.md](../CONTRIBUTING.md#what-check_stack-enforces).

## Rules
The guarantees and limits people see are in [docs/outlook.md](../docs/outlook.md#security-model); these are the rules that keep them.

### The policy is enforced in the sidecar, at execution
Agents reach `/mcp` over the `agents` network, so the tool list is not the control: every tool checks the stored policy when it runs (the level per service, the allowed recipients, `self-events` refusing attendees, shared mailboxes read-only). An agent calling the endpoint directly gains nothing a lower level would not give it. Never add a tool that changes the policy, the allowed recipients or the shared mailboxes, or that returns the token: those are set only on the page, under the lollo's own Access application (`check_lollo_audience`), which agents cannot forge.

### Agents get only text a reader would see
Every subject, location and text a tool returns comes through `gate.py` from `screening.py`'s `readable`, never from Graph's fields: it leaves out what the sender hid (styling, comments, the title, Outlook-only text, code, images' descriptions) and the characters a reader can't see, and keeps within the limits of the mail screen's judge (12,000 characters a part, 32,000 in all; a longer part keeps its start and its end). Never return `bodyPreview`: Microsoft makes it from the whole body. Names and addresses go through `one_line`. The text is read from the `ScreenRequest`, after its bodies were cut, so agents never get text past what the screen would be sent. It is detection by rules, not a browser: text hidden in a way the reader doesn't know still comes through ([lollo-common](../lollo-common/README.md#files)). `tests/test_readable_text.py`, `tests/test_screening.py`.

### Screening decides before a tool answers
With the person's switch on, every tool that returns a subject, text, attachment or attachment name, or makes a draft that quotes a message, goes through the gate first; `test_no_tool_reads_third_party_text_itself` fails for a tool that reads Graph's fields. What a verdict gives is `reading` in `lollo_common.mailscreen`, never decided here: a stranger's `suspect` or `high` item is withheld, a trusted sender's is delivered with the codes, and no verdict means `unscreened`, which delivers.
- A withheld answer holds the id, the sender's address, the level, the codes and the page's address: never a word of the subject or text.
- Only the page changes the switch, the trusted list or a release. Never add a tool that does, or that shows the trusted list.
- A sender is verified only by Exchange's own headers, read strictly (`senders.py`); anything missing, doubled or odd is not verified. A message whose sender can't be read is withheld, since the screen can't check a sender it isn't told of. A reply-to address that can't be read counts as one at another domain (`read_reply_to`), for the same reason. An invitation's organizer is never trusted.
- A failed check takes nothing back: an item on the withheld list stays withheld until the person releases it, or a complete verdict finds it clean.
- Turning the switch off (`Service.set_screening`) or disconnecting ends what is queued: nothing more goes to the model.
- Verdicts and releases are kept by content, never by message id alone: Graph's ids change on a move.
- A list says `pending` for what isn't judged in time, never `unscreened`, so a long list is no way round the screen.
- The logs hold the start of a key, levels and codes. `screening.db` holds a withheld item's sender and subject, for the person, and never a message's text.
- It is detection, never a boundary: no level, recipient rule or other check relaxes because of a verdict.

`tests/test_gate.py`, `tests/test_senders.py`, `tests/test_screenstore.py`, `tests/test_page.py`.

### The token stays in this container
The session (bearer and refresh tokens) is sealed with `OUTLOOK_SECRET`, which lives only in this service's environment, on `outlook-data`, which nothing else mounts. Never log the tokens or write them unsealed, never pass the service a proxy (pipelock must never see the token), and never mount `outlook-data` elsewhere. `OUTLOOK_SECRET` is never rotated by lolloctl; replacing it makes the stored session unreadable, and the person reconnects. Tokens are stored only for the connection that asked for them (`SessionStore.connection`): the person may connect another account while Microsoft answers, and one account's tokens under another's name would open the wrong mailbox. A request refused with 401 is not repeated once the connection has changed.

### `backup` does not copy `outlook-data`
A backup should not carry a live mail credential, and reconnecting is cheap. Keep it out of `lolloctl backup`.

### What `check_outlook` refuses
With the profile on, `check_outlook` refuses:
- a `lollo-outlook` service that is missing, not hardened (`check_hardened`) or with a host mount (`check_sidecar`);
- a `lollo-outlook` on networks other than exactly `default` and `agents`, or mounting anything but `outlook-data` at `/data` (its `/tmp` tmpfs aside);
- an `OUTLOOK_SECRET` shorter than 32 characters.

Whatever the profiles, `outlook-data` may be mounted only by `lollo-outlook`, and no `volumes_from` may name `lollo-outlook` or a service that mounts `outlook-data`. With `lollo-pipelock`, the app-server's `NO_PROXY` and `no_proxy` must list `lollo-outlook` (`check_pipelock`).

### Docs never claim more than is true
Graph is supported; how the token is obtained (FOCI redemption of the browser's first-party refresh token) is not, and a strict tenant can refuse it. The allowed-recipients list guards the account's identity, not the data an agent can read within its level. `outlook_client.py` is the one place that knows Graph's shapes and the redemption; when Microsoft changes either, fix it there (and `bookmarklet.py`, if the web app changes how it caches its session).

## Build and test
From a clone, `lolloctl up` builds the image; a release pulls it. The tests need only Docker:
```bash
tests/run-sidecar.sh outlook            # pytest in the image's test stage, plus the connect bookmarklet's tests (node --test, tests/*.test.mjs) when no args are given
tests/run.sh outlook                    # the CLI's checks, route and MCP group for this profile
node --test tests/mcp-servers.test.mjs  # lib/mcp-servers.mjs, the outlook group included
```
Run them before changing this directory or `lollo-common/`.

The tests never use the network: Graph and Microsoft's token endpoint are an `httpx.MockTransport`, Access tokens follow the vault's `make_jwt` pattern, and a canary mail body is asserted to reach the agent but never the logs.

## Upstream seams
These are the Lettuce behaviours Outlook depends on (all of them are listed in [CONTRIBUTING.md](../CONTRIBUTING.md#upstream-seams)):
- The shared MCP list accepts the `http` entry of only `name`, `transport` and `url`, and `lolloctl mcp` writes it into `/root/.letta/mcp-home/.letta/settings.json`.
- `HTTP_TIMEOUT_SECONDS` stays below the 120 s Lettuce's MCP bridge gives a tool call (see `config.py`).
