# pipelock

The image of the per-stack egress proxy, [pipelock](https://github.com/pipelab-org/pipelock), and its config. A stack runs it twice, from the same image, in two roles:
- **`lollo-pipelock`** (the `lollo-pipelock` profile): the agents' only way out. The app-server's network namespace (letta-code, the agents' shells, the BFF, channel-gateway) sits on internal networks with this as the only way out. SearXNG, the DuckDuckGo reader and News Radar send their traffic through it too.
- **`lollo-browser-pipelock`** (the `lollo-browser` profile): the only way out of the browser's engine.

Each checks destinations, reads pages fetched through its `/fetch` endpoint, and signs a receipt for every decision. Neither intercepts TLS, so for HTTPS each sees only the host name.

For users and admins (what it does and does not do, running it, reading the receipts): [docs/egress-firewall.md](../docs/egress-firewall.md).

![Pipelock as the agents' only way out, and what it checks](../docs/diagrams/egress-firewall-architecture.svg)

An interactive version, [egress-firewall-architecture.html](../docs/diagrams/egress-firewall-architecture.html), opens in a browser from a clone of this repo.

## Files
| File | What it does |
|---|---|
| `Dockerfile` | Builds pipelock from source at a pinned release (`PIPELOCK_VERSION`, with the tag's commit checked) without the `enterprise` build tag, and fails when anything under `enterprise/` would be linked in, so the binary is Apache-2.0 only. Runs on Alpine as user 65532, which owns `/data`. Health check: `pipelock healthcheck`. |
| `entrypoint.sh` | Reads `PIPELOCK_ROLE` (`agents` or `browser`; anything else exits 2). Writes `/tmp/pipelock.yaml`: `pipelock.yaml` with, at its `@lollo-blocklist@` line, the blocklist of `shipped-blocklist` then the stack's `LOLLO_DENY_HOSTS`. For `agents` only, it then adds the private destinations of `PIPELOCK_ALLOW_PRIVATE`: names go into `trusted_domains`, a `.domain` suffix as the domain and `*.domain`, addresses and CIDR ranges into `ssrf.ip_allowlist`; names and single addresses also go into `response_scanning.exempt_domains`, at its `@lollo-response-exempt@` line. For `browser`, it exits 2 when `PIPELOCK_ALLOW_PRIVATE` is set at all, or when `pipelock.yaml` has `trusted_domains` or `ssrf`. A list is refused whole (exit 2) when an entry is malformed or there are more than 500, and the written config is checked with `pipelock check`. Then it removes both lists from its environment (pipelock's DLP would otherwise take a request to a listed host for a leak of the variable), creates the receipt signing key on `/data/keys` on first start and never replaces it, rewrites its public half for `verify-receipt`, and runs `pipelock run` on `0.0.0.0:8888` with the written config. |
| `shipped-blocklist` | Pipelock's own blocklist (pastebin, transfer.sh, ...), one entry per line: setting a blocklist replaces it, so the entrypoint writes it first. `tests/run-pipelock.sh` holds it to `pipelock generate config --preset balanced`. |
| `pipelock.yaml` | The policy, baked into the image and the same for both roles and every stack but the lists the entrypoint writes: balanced mode, the shipped blocklist plus every stack's hosts, 1200 requests per minute per site (model calls included), prompt injection in `/fetch` pages blocked instead of logged, the forward proxy on (no TLS interception, 30 minute idle timeout for long LLM calls), metrics only on `127.0.0.1`, and the signed flight recorder in `/data/evidence`, with its "still running" entry every 15 minutes. |

## How it plugs in
- **The agents' instance** (`compose/pipelock.yml`, `compose/pipelock-proxy.yml`): `lollo-pipelock`, behind the `lollo-pipelock` profile.
  - `PIPELOCK_ROLE=agents` and `PIPELOCK_ALLOW_PRIVATE`, computed by lolloctl; never `LOLLO_DENY_HOSTS` (see [Every stack's own hosts are refused](#every-stacks-own-hosts-are-refused)).
  - `extra_hosts: host.docker.internal:host-gateway`, so it can reach a model server on the host.
  - On the `agents` network (internal, `compose/networks.yml`), where the app-server's namespace reaches it, and on `default`, its way out.
  - Volume `pipelock-data`.
- **The browser's instance** (`compose/browser.yml`): `lollo-browser-pipelock`, behind the `lollo-browser` profile.
  - `PIPELOCK_ROLE=browser` and `LOLLO_DENY_HOSTS`, never `PIPELOCK_ALLOW_PRIVATE`.
  - On `browser` (internal, the engine's only network) and `default`.
  - Volume `browser-pipelock-data`.
- **Both instances:** image `lollo-pipelock:local`, built by `up` from this directory. Read-only root, `/tmp` on tmpfs, `cap_drop: [ALL]`, `no-new-privileges`, memory and process limits. No published port; the tunnel never routes to them.
- **Volumes:** `pipelock-data` and `browser-pipelock-data` (`lollo-<name>_...`) hold each instance's signing key and receipts. They outlive their profile; `remove` deletes them with the stack (`compose down -v`).
- **Proxy settings** (`compose/pipelock-proxy.yml`), merged by the `compose` wrapper (`lib/common.sh`) only with the profile:
  - **Proxy variables:** `HTTPS_PROXY`, `HTTP_PROXY` and their lowercase forms set to `http://lollo-pipelock:8888` on the app-server, the BFF, channel-gateway, `ddg-mcp` and `searxng`. `NODE_USE_ENV_PROXY=1` on the app-server and channel-gateway (Node); the BFF's Bun follows the variables without it.
  - **`NO_PROXY`:** a hand-kept list of the services agents call inside the stack (`lollo-vault`, `lollo-gmail-triggers`, `lollo-news-radar`, `lollo-outlook`, `lollo-browser`, `landing`, the search sidecars, `google-mcp`, `gotenberg`, `lollo-pipelock`, localhost). Nothing outside the stack is in it: from the namespace, `host.docker.internal` and the operator's private destinations are reachable only through pipelock.
  - **SSH drop-in:** `/etc/ssh/ssh_config.d/lollo-egress.conf` on the app-server and the BFF, with `ProxyCommand nc -X connect -x lollo-pipelock:8888 %h %p`, so SSH and git over SSH go through a CONNECT tunnel.
  - **News Radar:** `NEWS_RADAR_PROXY`.
  - **App-server networks:** `agents` and `lettuce-ingress` only (`!override`).
- **`/fetch`:** the agents' listener serves `http://lollo-pipelock:8888/fetch?url=...`. The `fetching-web-pages` skill ([agent-skills/](../agent-skills/README.md)) tells agents to read pages through it; `lolloctl skills` installs it.
- **lolloctl:**
  - `check_stack` refuses, whatever the profiles, a service other than its own instance mounting `pipelock-data` or `browser-pipelock-data`, or a `volumes_from` that reaches them.
  - With the profile, `check_pipelock` holds `lollo-pipelock`'s hardening and role, the app-server's networks, who joins `agents` and `lettuce-ingress`, the proxy variables on the namespace's three containers, the SSH drop-in, and `NO_PROXY`.
  - With the browser, `check_browser` holds `lollo-browser-pipelock`'s. Every `check_stack` rule: [CONTRIBUTING.md](../CONTRIBUTING.md#what-check_stack-enforces).
  - `profiles` turns each on and off for every stack; `stale_services` removes the container when the profile goes.
  - `receipts` (`--browser` for the browser's chain) verifies the receipts and writes HTML reports (`pipelock_setup`, `pipelock_run`): a one-off container of the same image with no network, no capabilities and the volume read-only. `receipts --prune` removes old sessions, in the same container with the volume writable (`pipelock_change`).
  - `backup` copies both volumes, read-only, whenever they exist.
  - `status` warns when the agents' instance is not running.

## Rules

### Pipelock is the agents' only way out, and checks hosts only
With the profile, the app-server's namespace is on two internal networks, `agents` and `lettuce-ingress`, and `lollo-pipelock` is the only member of either with a route out. A process that ignores or unsets `HTTPS_PROXY` gets no route and no external DNS answer, so every connection out leaves a receipt: allowed or refused, with its destination, and for a tunnel its byte count.

That is all it is:
- **Host names only.** There is no TLS interception, so for HTTPS pipelock sees the host name, never the content.
- **Any public host is allowed.** Data can still leave to any public host, recorded but not prevented.
- **What it checks:** the blocklist, private addresses, data hidden in host names, rates.
- **Content only through `/fetch`.** It scans content only for pages fetched there, where `pipelock.yaml` turns prompt injection from balanced mode's log-only warning into a block (`tests/run-pipelock.sh` checks it).

Docs say "the agents' only way out, recorded, host names only", never "a boundary for data" ([docs/egress-firewall.md](../docs/egress-firewall.md#what-it-does-not-do)).

Outside the namespace, the vault, `google-mcp`, Gmail triggers, `lollo-browser` (its push notifications) and the notifications service connect directly by design. Without the profile none of this holds, and there is no egress control.

For the browser's engine, `lollo-browser-engine`, its own instance is the same kind of boundary. That container's only network is `browser`, which is internal and holds only the engine, `lollo-browser` and `lollo-browser-pipelock` ([compose/README.md](../compose/README.md#the-browsers-engine-has-one-way-out); `check_browser` refuses a stack where it is not). So every request a page makes goes through it, and it refuses private, loopback and link-local addresses, also when a name is rebound to one.

### The browser's pipelock never reaches private destinations
Pipelock's `trusted_domains` and `ssrf.ip_allowlist` skip its internal-address check, which would give a page in the browser's engine a way to the stack's services or the LAN. So `lollo-browser-pipelock` never gets them:
- `pipelock.yaml` sets neither;
- the entrypoint exits 2 in the `browser` role when `PIPELOCK_ALLOW_PRIVATE` is set or when `pipelock.yaml` has either key;
- `check_browser` refuses a stack that passes it that variable or another role.

The engine never shares an instance with the agents, whose instance has these exceptions: `check_stack` refuses `lollo-pipelock` on the `browser` network.

### The agents' private destinations come from the operator
`lollo-pipelock` refuses private, loopback and link-local addresses except what lolloctl passes as `PIPELOCK_ALLOW_PRIVATE`:
- `host.docker.internal`, when `config.env`'s `PIPELOCK_HOST` is `yes` or missing (new installs ship `no`; `lolloctl up` writes `yes` once into an older `config.env`);
- `config.env`'s `PIPELOCK_DIRECT` for every stack;
- the stack's own `PIPELOCK_DIRECT`.

`pipelock_direct` accepts host names, `.domain` suffixes, IP addresses and CIDR ranges, and refuses anything else. It accepts a port on an entry and drops it: pipelock's lists match hosts, not ports, so a listed host is allowed on any port. Pipelock itself refuses a range that overlaps cloud metadata addresses (for example `fd00::/8`).

Pipelock scans plain-HTTP answers its forward proxy relays for prompt injection, SSE streams included, and cuts a stream that matches. So the agents' named private destinations and single addresses are also `response_scanning.exempt_domains`: a local model's reply that discusses prompt injection streams whole. DLP on what is sent to them still applies. A range cannot be exempted (pipelock's list takes hosts), so name a model server, or give its single address, rather than a range.

lolloctl computes the variable, never `stack.env`, so nothing written into the stack's own files can widen it.

### Every stack's own hosts are refused
`compose/browser.yml` passes `LOLLO_DENY_HOSTS` to the browser's instance: the Lettuce and lollo hosts of every stack on this host and the Access team domain. lolloctl computes it (`deny_hosts`) and never reads it from `stack.env`. The agents' instance never gets it: the BFF's own calls leave through that one, and it checks every Lettuce sign-in against the Access team domain's keys (`https://<team>.cloudflareaccess.com/cdn-cgi/access/certs`), so the list would break sign-in. Agents hold no Access session to use those hosts with; the browser, which can hold the person's Google session, is the one that must never reach them. `check_pipelock` refuses the variable on the agents' instance.
- **Written after pipelock's own list.** The entrypoint adds them to the blocklist after pipelock's shipped list, which it must carry (`shipped-blocklist`), since setting a blocklist replaces the shipped one.
- **Why it matters for the browser.** For the browser's engine this keeps a task holding a Google session from completing the person's Access sign-in ([browser/README.md](../browser/README.md#the-only-way-out-is-pipelock)). For the app-server, which has no Access cookie, it changes nothing it needs.
- **Query values too.** Pipelock also refuses a URL that names a denied host in a query value (its nested-URL scan), such as a search for it.
- **On a pipelock upgrade,** `tests/run-pipelock.sh` fails if the shipped list changed: update `shipped-blocklist` to match.
- **The check.** `check_browser` refuses a stack with the browser whose `lollo-browser-pipelock` lacks the stack's own hosts.

### `NO_PROXY` lists every service called inside the stack
`NO_PROXY` in `compose/pipelock-proxy.yml` is a hand-kept list. A service that agents or the executor call inside the stack (a new lollo sidecar, a new upstream service) goes in it, and on the `agents` network, or the namespace cannot reach it at all.

`check_pipelock` requires `lollo-vault`, `lollo-gmail-triggers`, `lollo-news-radar`, `lollo-outlook`, `lollo-browser` and `landing` in it, so pipelock never sees the vault's values (which agents also pipe into `lollo-browser`'s tools) the executor's token or Outlook's mail.

### Its key and receipts stay on its volume
Each instance's signing key and receipts live only on its own volume, `pipelock-data` or `browser-pipelock-data`. The entrypoint generates the key once, and lolloctl never rotates it. Nothing else mounts either volume but `backup`'s and `receipts`' one-off containers, read-only, and `restore`'s, which puts a backup back into it.

One exception is writable: `receipts --prune`, which removes old sessions. That container could reach the signing key too, so it runs only lolloctl's own script (`RECEIPTS_CHANGE`), which takes session names as arguments, refuses any that is not `proxy.run.` and 32 hex digits before it moves anything, and touches only those sessions' files. The rest of the rule is in [lib/README.md](../lib/README.md#receipts-are-removed-only-whole-verified-and-by-the-operator).

### Idle pipelocks write every 15 minutes
`flight_recorder.completeness.heartbeat_interval` is 15 minutes for both roles, not pipelock's default of one. The signed entry shows that pipelock was up and that nothing is missing between two others, so the interval is how closely a silent stop can be dated; at one a minute, these entries were almost all an idle stack's records. Receipts of connections are written with the connection, whatever the interval.

### Licence
The image is built without the `enterprise` build tag, and the build fails when anything under `enterprise/` would be linked in, so the binary stays Apache-2.0 only. Pipelock's per-client policies (`agents:`) need a licence key, so each role is its own process with its own config.

## Build and test
```bash
tests/run-pipelock.sh          # the built image and its config against a real pipelock, both roles (Docker, no internet)
tests/run-egress-acceptance.sh # the agents' way out with the real app-server and BFF images (Docker, no internet)
tests/run.sh pipelock          # the CLI's checks and wiring (stubbed docker)
tests/run.sh receipts
shellcheck -x pipelock/entrypoint.sh
```

`tests/run-pipelock.sh` runs the image twice on an internal Docker network. The agents' role lists a web server's names, `host.docker.internal` and a second server's address as a CIDR, and its `LOLLO_DENY_HOSTS` names one of those servers. The browser's role gets no list. It checks:
- **Agents' role:**
  - a clean page passes, and a page with prompt injection and an unlisted private address get a 403;
  - the listed names and the CIDR address pass;
  - a CONNECT tunnel to port 22 works, and its log line carries a byte count;
  - a malformed `PIPELOCK_ALLOW_PRIVATE` stops it at start.
- **Browser's role:**
  - the agents' listed destinations get a 403;
  - any `PIPELOCK_ALLOW_PRIVATE`, or a missing role, stops it at start;
  - its written config has no `trusted_domains` or `ssrf`.
- **Both roles:**
  - the denied host gets a 403 in any case and with a trailing dot, and the written config still blocks the shipped list;
  - `shipped-blocklist` matches pipelock's preset, and a malformed `LOLLO_DENY_HOSTS` stops it at start;
  - the injection's receipt is a signed block;
  - the live chain verifies as a prefix (what `receipts` checks), and once pipelock stops, the whole chain verifies with its end sealed;
  - `pipelock check` accepts the written config, and a session's first line says 900 seconds between "still running" entries.
- **`lolloctl receipts`,** with lolloctl's own functions on a third pipelock that is killed and started again:
  - a cut-off last line is "not sealed yet" until pipelock starts, then a crash;
  - the cut-off file shortened or rewritten after the seal, and a closed session shortened, count as damage;
  - `--prune` removes the old sessions, the crashed one included, while pipelock runs; the rest verifies then and after another start; when the rest does not verify, every file is back as it was.

`receipts` reads the text of pipelock's report, since `--json` gives no findings. On a pipelock upgrade that rewords it, this suite fails: update `receipts_crashes` in `lolloctl`, and `torn` and `seal` in `tests/run.sh`.

`up` rebuilds the image after a change to this directory. On macOS with Colima, point `TMPDIR` at a folder under your home, which Colima shares.

## Upstream seams
Listed in [CONTRIBUTING.md](../CONTRIBUTING.md#upstream-seams), under `compose/pipelock-proxy.yml`:
- **letta-code** runs on the Node of its own image, which follows `HTTPS_PROXY` with `NODE_USE_ENV_PROXY=1` from 22.21 (22.23 since Lettuce v0.42.3), so its calls to the model provider and to MCP servers outside the stack go through pipelock. On every `lolloctl upgrade`, check `node --version` in the app-server, and that `NO_PROXY` still covers what letta-code calls inside the stack. Node also warns on stderr that its proxy agent is experimental, in every process that uses it, agents' tools included. That is left alone: hiding it needs `NODE_OPTIONS`, which upstream's image sets and an overlay may not redefine. The executor's cron line unsets the variable, since everything it calls is inside the stack.
- **The BFF** runs on Bun, whose `fetch` and `node:https` follow the proxy variables by default; so does the `web-push` library it sends notifications with.
- **channel-gateway** runs letta-code's image, but none of its channel clients, installed at start, follows the proxy: Telegram's (grammy) builds its own HTTPS agent, and Slack's (`@slack/bolt`, its Web API and its socket) and WhatsApp's (Baileys) connect directly. Behind pipelock they fail to resolve their hosts and nothing is logged (checked with letta-code 0.34.121). So `telegram`, `slack` and `whatsapp` are refused beside `lollo-pipelock` (`channel_profiles`) until letta-code passes them a proxy agent.
- **SSH** works through the drop-in because the app-server ships OpenBSD `nc` (`-X connect`), and both images' `/etc/ssh/ssh_config` include `/etc/ssh/ssh_config.d/*.conf`. The BFF's image has no `nc`, so its remote pi worker cannot connect until Lettuce adds `netcat-openbsd` there.
- **searxng** documents only `outgoing.proxies`, and follows the proxy variables only because its HTTP client (curl_cffi) defaults to `trust_env`; ddg-mcp's clients (httpx, curl_cffi) do too.
