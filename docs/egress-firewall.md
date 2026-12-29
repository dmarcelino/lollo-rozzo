# Egress proxy (pipelock)

The `lollo-pipelock` profile gives each stack its own [pipelock](https://github.com/pipelab-org/pipelock),
an egress proxy for AI agents, and makes it **the agents' only way out**. The app-server, where
letta-code, the agents' shells and subagents run (and Lettuce's BFF and messaging gateway,
which share its network), loses its direct route to the internet. Whatever leaves it goes through
pipelock, which checks where each connection goes, blocks some destinations, and writes a
**signed receipt** for every decision. That covers web requests, model calls, package installs
and SSH alike. A tool that ignores the proxy simply gets no route and no DNS answer. New
installs start with the profile on ("Turning it on").

Pipelock checks **hosts, not content**: it does not see inside HTTPS. With this profile you get
one supervised exit and a record of every destination; you do not get a filter on what is sent
to an allowed site, and any public site is allowed. Read "What it does not do" before relying
on it.

The agents' browser (the `lollo-browser` profile, which needs this one) has a pipelock of its
own, so the pages it loads never get the exceptions you make for agents (see "The browser's
engine").

![Pipelock as the agents' only way out: what it allows, refuses and records](diagrams/egress-proxy-flow.svg)

An interactive version, [egress-proxy-flow.html](diagrams/egress-proxy-flow.html), opens in a browser from a clone of this repo.

How pipelock is built and wired, for developers: [pipelock/README.md](../pipelock/README.md).

## What it does
- **The only way out** (`compose/networks.yml`, `compose/pipelock-proxy.yml`): the app-server
  sits on two internal networks:
  - one shared with the services agents call inside the stack (the vault, Gmail triggers,
    News Radar, the browser's tools, the search sidecars, Google Workspace) and with pipelock;
  - one shared only with the Cloudflare tunnel, which brings your requests in.

  Neither leads out of the host, so `env -u HTTPS_PROXY curl`, a raw socket or a DNS lookup of
  an outside name goes nowhere. `lolloctl check` refuses a stack where the app-server is back on
  a network with a way out.
- **Proxy settings**: `HTTPS_PROXY`/`HTTP_PROXY` in the app-server (letta-code itself, with its
  calls to the model provider, and agent shells, Claude Code and Codex subagents, `npm`, `pip`,
  `git`, `curl`...), in Lettuce's BFF (its calls to Google, to push services and to model and
  image servers), in SearXNG, in the DuckDuckGo reader and in News Radar. Traffic inside the
  stack (the vault, Gmail triggers, News Radar, the browser's tools, the search sidecars,
  localhost) stays direct: pipelock must never see the vault's values, which agents also type
  through the browser, and `lolloctl check` refuses a stack where it would.
- **SSH** (see "SSH"): every `ssh` and `git` over SSH in the app-server goes through pipelock on
  its own, with nothing to set up.
- **Destination checks** (balanced mode, `pipelock/pipelock.yaml`):
  - a short built-in blocklist of paste and file-drop sites (pastebin, transfer.sh, ...);
  - private, internal and cloud-metadata addresses (SSRF): the LAN, the host, `169.254.169.254`,
    except what you list in `PIPELOCK_DIRECT` and, with `PIPELOCK_HOST=yes`,
    `host.docker.internal` (see "A model server or a machine on your network");
  - data hidden in host names (long random-looking subdomains);
  - at most 1200 requests per minute to one site (each plain-HTTP request and each HTTPS
    connection counts, letta-code's model calls included), which only stops runaway loops.
- **Page checks, for pages read through `/fetch`.** Agents that follow the
  `fetching-web-pages` skill read pages through `http://lollo-pipelock:8888/fetch?url=...`. Pipelock
  fetches the page itself, so it checks the whole URL for secrets and the page's text for
  prompt injection, and returns the text as JSON. A page with prompt injection is **blocked**
  (pipelock's balanced mode would only log a warning and hand the agent the page): the agent
  gets a 403 with `"block_reason": "response contains prompt injection: ..."` and a block
  receipt is signed. A page that only discusses prompt injection can be refused too; the agent
  tells you, and you decide.
- **Signed receipts.** Every allow and block is written to a hash-chained log, each entry signed
  with the stack's own Ed25519 key, and every tunnel's log line carries its byte count. Since
  nothing leaves the app-server another way, they show every place the agents' tools reached.

## SSH
The app-server gets a small SSH setting (`/etc/ssh/ssh_config.d/lollo-egress.conf`) that sends
each connection through a pipelock tunnel. So `git push` to a `git@github.com:` remote, `ssh` to
a server on the internet, and `ssh` to a machine on your network that you listed in
`PIPELOCK_DIRECT` all work as before. Each connection leaves a receipt with the host, the port
and how many bytes went through it.

A machine on your network that is not listed is refused: `ssh` says `Proxy error: HTTP/1.0 403
Forbidden`. The `fetching-web-pages` skill tells agents to say which host they need instead of
looking for another way. An agent that skips the setting (`-o ProxyCommand=none`) has no route
at all.

## The browser's engine
With the `lollo-browser` profile, the browser's engine (`lollo-browser-engine`, the container
where Chromium loads pages) is on a network of its own that has no route out of the host. The
only other containers on it are `lollo-browser`, which drives it, and the browser's own
pipelock, `lollo-browser-pipelock`, so every request a page makes, to the internet or to an
address inside the host, goes through it. It refuses private, loopback, link-local and
cloud-metadata addresses, also when a site's name changes to point at one.

It is a separate instance from the agents' pipelock on purpose. The model server and the LAN
machines you let agents reach (`host.docker.internal`, `PIPELOCK_DIRECT`) stay out of a page's
reach, and `lolloctl check` refuses a stack that would hand them to it. `lolloctl check` also
refuses a stack where the engine joins another network or another container joins this one.

It is still only a destination check: it does not see inside HTTPS, it lets through any site not
on its short blocklist, and it does not make what a page shows the agent safe
([docs/browser.md](browser.md) has the browser's own security model). The host's own public
address counts as public, so a page can reach any port the host serves on it.

One thing it refuses for the browser alone, by any route (a link, a redirect, a frame, a page's
script): your stacks' own Lettuce and lollo pages and your Access sign-in page. A browser task
that holds a Google session could otherwise sign in to your pages through Access, and then
approve its own vault requests as you. `lolloctl check` refuses a stack with the browser whose
pipelock lacks them. A stack you add reaches the other stacks' lists at their next
`lolloctl up`.

## What it does not do
- **It does not limit which public sites agents reach.** Any site not on the short blocklist is
  allowed. An agent misled by a page can still send what it holds (its memory, a conversation,
  a mail it read) to a site of the attacker's choosing, over HTTPS or SSH. What changes is that
  it cannot do so without leaving a receipt, and without going through the blocklist and the
  checks on host names.
- **No content checks on HTTPS.** There is no TLS interception, so for normal HTTPS requests and
  SSH tunnels pipelock sees only the host name: not the path, the request or the response.
  Secrets in a request body, or prompt injection in a page fetched with `curl`, pass unseen.
  Only `/fetch` sees content.
- **Allowed sites can still receive uploads.** GitHub, package registries and the model
  provider itself accept uploads to an attacker's own account, and host-level checks can't tell
  accounts apart.
- **Sanctioned tools still carry small amounts of data in URLs:** the agents' web search and page
  reader, the browser and News Radar's sources go where the agent tells them, recorded but not
  stopped.
- **Mail through Google Workspace is not recorded.** With the `google` profile, mail an agent
  sends through `google-mcp`, and attachments it has `google-mcp` fetch from a URL the agent
  chooses, go out on `google-mcp`'s own direct route, outside pipelock: no receipt shows them.
- **The keys and logins in the app-server stay there.** Provider API keys and tool logins sit
  where agents run; this profile records where they could be sent, it does not move them.
- **Outside the app-server, services connect directly by design:** the vault, Google
  Workspace, Gmail triggers, the notifications service and the browser's service (its push
  notifications). None of them runs agent code.
- **Blocklists don't stop a determined leak.** An attacker can use a site that is not on the
  list. Plain personal data (an address, an email's text) sent to such a site is not detected.
- **Prompt-injection checks are pattern matching.** They catch common phrasings, not text
  written to evade them. Treat every page as data either way.
- **Request bodies are only warned about.** Pipelock's check for secrets in a plain-HTTP request
  body only writes a warning to its log (and it never sees HTTPS bodies). Secrets in a URL are
  blocked.
- **Receipts are signed by the operator's key.** They show what this pipelock decided and that
  it was this key; they don't prove the operator honest.

## What stops working
- **The messaging channels: Telegram, Slack and WhatsApp.** Their clients ignore the proxy, so
  they cannot reach their services through pipelock: `lolloctl profiles` and `up` refuse the
  `telegram`, `slack` and `whatsapp` profiles beside `lollo-pipelock` until they can
  ([tracking issue](https://github.com/dmarcelino/lollo-rozzo/issues/111)). Keep the channel or pipelock; since each
  stack has its own list, only the stack that needs a channel has to go without pipelock.
- **Lettuce's remote pi worker.** The BFF runs it over SSH, and Lettuce's BFF image has no tool
  to open the pipelock tunnel yet, so its runs fail while the profile is on. lolloctl cannot see
  whether you use it. The fix belongs in Lettuce's image; once it lands, the SSH setting above
  covers it with no change here (same [tracking issue](https://github.com/dmarcelino/lollo-rozzo/issues/111)).
- **Other protocols that can't use a proxy:** a database on the internet, SMTP, UDP, `ping`.
  HTTP/3 falls back to HTTPS on its own. A TCP client that can speak HTTP `CONNECT` still works.
- **Everything, while pipelock is down.** With nothing else leading out, a stopped pipelock
  stops model calls, web requests and SSH alike. `lolloctl status` warns when it is not running;
  `lolloctl up <name>` starts it again, and Docker restarts it on its own after a crash.

## Running it

### Turning it on
New installs have it on: the example `config.env` sets
`PROFILES=cloudflared,google,search,codex,claude,lollo-vault,lollo-pipelock`, the list Lettuce
suggests plus the vault and pipelock, so every stack starts with pipelock as its agents' only
way out, recording where they connect and refusing private addresses. It also sets
`REQUIRED_PROFILES=cloudflared,lollo-pipelock`, the host minimum: a stack given a list of its own
(`lolloctl profiles <name> <list>`) keeps pipelock too, and `profiles` and `up` refuse a list
without it. What that costs:
- **A slower first `up` from a clone.** `up` builds the image (`pipelock/Dockerfile`) from
  pipelock's source at a pinned release, without its separately licensed enterprise code; a
  release pulls it instead.
- **Machines on your network are refused until you list them** in `PIPELOCK_DIRECT`, and a
  model server on the Docker host until you set `PIPELOCK_HOST=yes` (see "A model server or a
  machine on your network").
- **While pipelock is down, model calls and web requests stop** (see "What stops working").
- **`telegram`, `slack`, `whatsapp` and `pi` cannot run beside it yet**: to use one on a stack, remove
  `lollo-pipelock` from `REQUIRED_PROFILES` in `config.env`, then give that stack a list without
  it, `lolloctl profiles <name> <list>`; the other stacks keep pipelock.

`lolloctl apply` installs the `fetching-web-pages` skill with the others (`lolloctl skills all`);
the profile alone does not.

An existing install keeps its list: `lolloctl` never rewrites a `config.env` you have, nor adds
a minimum to it. To turn it on, list the machines on your network that agents use in
`PIPELOCK_DIRECT` first (see below; until then they are refused), then:
```bash
lolloctl profiles cloudflared,search,lollo-pipelock   # your current list plus lollo-pipelock
lolloctl skills all                             # installs the fetching-web-pages skill
```
That changes the default, which every stack without a list of its own runs; give each stack that
has one its list with `lolloctl profiles <name> <list>` (`lolloctl profiles` shows them). To keep
it on every stack from then on, add `REQUIRED_PROFILES=cloudflared,lollo-pipelock` to
`config.env`.
The first start creates the stack's receipt signing key. Turning the profile on or off recreates
the app-server and its neighbours, never the vault. Dropping the profile gives the app-server
its direct route back, removes the container and the proxy settings, and keeps the receipts.

**Stacks without it are named.** `lolloctl status`, `up` and `check` warn, once per stack, when a
stack runs `lollo-vault`, `google`, `lollo-gmail-triggers` or `lollo-news-radar` without
`lollo-pipelock`: its agents' connections are not recorded and the host's network is reachable.
The warning gives the `lolloctl profiles` command to run, or, on a stack with `telegram`,
`slack` or `whatsapp`, says that these cannot run beside pipelock yet. It only reports: the stack still passes `check` and
starts, and it is not one of `check`'s rules. A stack with none of those four profiles gets no
warning.

**The Docker Engine needs the DNS fix.** The internal networks keep agents from reaching outside
DNS only on a Docker Engine with the fix for CVE-2024-29018: 23.0.11 or later on 23.x, 25.0.5 or
later on 25.x, and any 26.0.0 or later (no 24.x release has it). With an older engine and a
stack on `lollo-pipelock`, `lolloctl init`, `up`, `check` and `status` warn once per command
that agents may reach outside DNS; they never refuse. A distribution package that backported the
fix gets the warning too, since its version number cannot tell.

### Reading the receipts
```bash
lolloctl receipts alfred                        # verify every receipt, list the sessions
lolloctl receipts alfred ~/alfred-receipts.html # HTML report of the newest session
lolloctl receipts alfred ~/r.html proxy.run.... # ... or of a listed session
lolloctl receipts alfred --browser              # the browser's own pipelock's receipts
lolloctl receipts alfred --prune 90 --dry-run   # which old sessions --prune 90 would remove
```
Pipelock refuses to verify a file that changes while it reads it, which a running pipelock
does with every request, so `receipts` tries three times. If it still fails while pipelock is
running, retry when the stack is quiet, or after `lolloctl down alfred`.

Pipelock seals a session when it stops. The running session, and any session whose pipelock
was killed rather than stopped, has no seal: `receipts` verifies it as far as it goes and labels
it `VALID PREFIX, END UNPROVEN`, since receipts lost at its end could not be noticed. A session that
was closed properly gets the same label when only its closing lines were removed: pipelock cannot
tell the two apart. While a later session follows, a lost receipt still shows, as damage.

**After a crash.** When the host or Docker's VM stops abruptly, pipelock can leave a half-written
last line. At its next start it signs a seal of the cut-off file as it found it. Pipelock's own
report then says `RESTART CONTINUITY FAILED` for good, so `receipts` adds what happened, and goes
on to list the sessions:
```
alfred: a crash cut off session proxy.run.00112233445566778899aabbccddeeff at 2026-01-31 23:59:58: its last line is incomplete, and whatever pipelock was writing then is lost
alfred: pipelock sealed what the crash left when it started again: the seal shows that the file has not changed since then, not that the crash was an accident
alfred: everything else verifies
```
Someone who cut the file off before pipelock started again would leave the same picture, so when
you look into an incident, check that the host really went down at that time. Until pipelock has
started again there is no seal: `receipts` then says that the records do not verify yet, and to run
`lolloctl up alfred`. For any other damage it says `the receipts do not verify` and fails: a file
changed after the seal, a closed session that has a later one and lost receipts at its end, a
session missing between two others. It says so too after two crashes in a row, when pipelock
crashed again in the very session that held the seal: pipelock does not accept a seal from a session
that is itself cut off. Such records never verify again;
[Records that no longer verify](#records-that-no-longer-verify) says what you can do.

Each start of pipelock is a session. The report shows each decision with its time, destination
and reason, and checks the signatures against the stack's public key. Both run in a one-off
container with no network and the receipts mounted read-only. Reports name every site the
agents reached: keep them private (they are written mode 600, and never inside this repo).

Expect some noise: each SearXNG search first tries HTTP/3 through the proxy, which pipelock
refuses (an SSRF block on `pipelock` itself) before the search goes through normally.

The signing key and the receipts live on the volume `lollo-<name>_pipelock-data`, which only
pipelock mounts; the browser's pipelock keeps its own on `lollo-<name>_browser-pipelock-data`.
`backup` copies both, and `remove` deletes them with the stack.

### Removing old receipts
Receipts are kept until you remove them; nothing does it for you. How fast they grow:
- **An idle pipelock** signs a "still running" entry every 15 minutes: about 2 KB each, so 0.2 MB a
  day. A stack with the browser has two pipelocks. These entries are also how closely you can date a
  pipelock that stopped without a word.
- **A busy one** adds about 3.5 KB per connection, model calls included: 1,000 connections a day
  are about 3.5 MB a day.

(Measured with pipelock 3.8.0. Older lollo-rozzo releases wrote that entry every minute, about 3 MB
a day for an idle pipelock. Those records stay as they are.)

```bash
lolloctl backup alfred /mnt/backup              # first: afterwards only a backup has them
lolloctl receipts alfred --prune 90 --dry-run   # what would go, and what stays
lolloctl receipts alfred --prune 90             # remove the sessions that ended more than 90 days ago
lolloctl receipts alfred --browser --prune 90   # the same for the browser's pipelock
```
- **Whole sessions, oldest first.** Each start of pipelock writes a chain of its own, so the rest
  still verifies without the oldest ones. A session that ran for months stays until it has ended
  that long ago, and the newest one always stays. The stack can keep running.
- **It checks before and after.** `--prune` verifies everything first and refuses damaged records
  (a sealed crash does not stop it). It sets the old sessions aside, verifies the rest, and only then
  deletes them; if the rest does not verify, it puts them back. If it is interrupted, `receipts` says
  that sessions are set aside, and the next `--prune` puts them back, or finishes deleting them.
- **It asks first.** From cron, add `--yes`.
- **No record shows it.** Nothing in the receipts says that sessions were removed, by you or by
  anyone else who can write to the volume: a backup is the only copy of what they held. Do not
  prune while you look into an incident ([incident-response.md](incident-response.md)).

A backup and a removal keep out of each other's way: `--prune` refuses while a backup of the stack
copies, and a backup waits until sessions have been moved and deleted.

#### Records that no longer verify
`--prune` refuses damaged records however old the damage is, so they keep growing. First find out
what happened: unless you can explain the damage (two crashes in a row, say), treat it as an
[incident](incident-response.md), and keep everything. If you can, start over. This removes **all**
receipts of that pipelock and its signing key; only the backup has them afterwards, with the key to
check them:
```bash
lolloctl backup alfred /mnt/backup
lolloctl down alfred
docker volume rm lollo-alfred_pipelock-data     # the browser's: lollo-alfred_browser-pipelock-data
lolloctl up alfred                              # pipelock makes a new key and a new chain
```

### A model server or a machine on your network
Pipelock refuses private addresses, and everything agents reach goes through it, so a model
server elsewhere on your LAN (Ollama, vLLM, a LiteLLM proxy) or a machine agents SSH into is
refused while the profile is on.

A model server on the Docker host is a choice too. With `PIPELOCK_HOST=yes` in `config.env`,
the agents' pipelock reaches `host.docker.internal` for every stack: point Lettuce at it. With
`no`, the default for new installs, pipelock refuses it as a private address and leaves a
receipt. `yes` opens every port of the host to the agents, not only the model server's, so set
it only when one runs there. One stack can reach the host instead with `host.docker.internal`
in its own `PIPELOCK_DIRECT`. An install from before this setting always reached the host: its
first `lolloctl up` writes `PIPELOCK_HOST=yes` into `config.env` and says so once, so nothing
changes until you set it to `no`.

List the others in `PIPELOCK_DIRECT`, comma-separated host names, `.domain` suffixes, IP
addresses or address ranges:
```bash
# config.env: for every stack
PIPELOCK_DIRECT=models.lan,10.0.0.5,192.168.1.0/24
# stacks/alfred/stack.env: added to the list above, for alfred only
PIPELOCK_DIRECT=gpu-box.lan,.build.lan
```
Then run `lolloctl up all` (or `up alfred`).
- **They still go through pipelock.** The agents' pipelock may reach those destinations; they
  get receipts like any other.
- **Name a model server, or give its address.** Pipelock scans plain-HTTP answers for prompt
  injection and cuts a stream that matches. Destinations listed by name or single address skip
  that scan, so a model's reply that discusses prompt injection streams whole. A range can't
  skip it.
- **Ports are not enforced.** A port after an entry (`10.0.0.5:11434`) is accepted and ignored:
  a listed host is reachable on any port. `lolloctl status`, `up` and `check` name such entries
  once per stack.
- **What is refused:** `*`, URLs and malformed ranges. Pipelock also refuses a range that
  overlaps cloud-metadata addresses, such as `fd00::/8`.
- **Never for pages.** The browser's pipelock never gets this list.

With the profile on, Node processes in the app-server also print `[UNDICI-EHPA] Warning:
EnvHttpProxyAgent is experimental` on stderr, so agents sometimes see it in a tool's output. It
is harmless: Node says its proxy support may change, not that something failed.

### When an agent is blocked
The agent gets a 403 with an `X-Pipelock-Block-Reason` header (or `blocked: true` and a
`block_reason` from `/fetch`, or `Proxy error: HTTP/1.0 403 Forbidden` from `ssh`).
The skill tells agents to report it rather than try another way. To see why, read the receipts
or `lolloctl logs alfred lollo-pipelock`. The policy is the same for every stack and lives in
`pipelock/pipelock.yaml`; after changing it, `lolloctl up all` rebuilds the image.
