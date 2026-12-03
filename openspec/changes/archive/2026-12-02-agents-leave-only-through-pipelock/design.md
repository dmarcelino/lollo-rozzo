# Design

## Context

See proposal.md for why. The facts that shape the approach, checked on 2026-12-02 against the pinned images (Lettuce v0.50.2, letta-code 0.34.70, pipelock 3.8.0) on Docker 29.5.2:

- **Topology today.** Every stack service is on `default`, which has a route out. The BFF and channel-gateway share the app-server's network namespace (`network_mode: service:app-server`, upstream), so the namespace's networks are the app-server's. `multi.yml` publishes no port. `cloudflared` reaches `app-server:8080`. The browser's engine is on the internal `browser` network with `lollo-pipelock` as its only way out.
- **An internal-only container gets no external DNS answers** (SERVFAIL from Docker's resolver) and no route: `curl https://1.1.1.1` fails at once.
- **Pipelock 3.8 Community** has one policy per process. Per-client profiles (`agents:` with listeners or source ranges) need a licence key, which the build forbids (`pipelock/README.md`, Licence). There are no byte budgets. Private destinations open only through `trusted_domains` (names, wildcards) and `ssrf.ip_allowlist` (CIDRs), both global, both forbidden while the engine shares the instance. A spike showed both work, and that an unlisted private address is still refused.
- **SSH through pipelock works.** CONNECT to `github.com:22` with a non-TLS payload is allowed in balanced mode, and `ssh -T git@github.com` reached GitHub. The app-server ships OpenBSD `nc` (`-X connect -x`). Both the app-server's and the BFF's `/etc/ssh/ssh_config` start with `Include /etc/ssh/ssh_config.d/*.conf`, and that directory is empty. The BFF's only `ssh` use is the remote pi worker (`bff/src/pi/runner.ts`), whose arguments pass no `-F` and no `ProxyCommand`. The BFF image has no `nc`.
- **Proxy support in the namespace.** letta-code (Node 22.23) follows the proxy variables with `NODE_USE_ENV_PROXY=1`, as today. The BFF runs on Bun 1.3, whose `fetch`, `node:https` and the `web-push` library all followed `HTTPS_PROXY` from an internal-only network. channel-gateway uses the same image as letta-code, but its Telegram client, grammy (installed at start by `--install-channel-runtimes`), builds its own HTTPS agent: `getMe` failed with `EAI_AGAIN` with and without `NODE_USE_ENV_PROXY`. letta-code calls `new Bot(token)` with no client options.
- **Upstream pins `host.docker.internal`** with `extra_hosts: host-gateway` on the app-server, so on an internal network that address is unreachable from the namespace and must be reached through the proxy.
- **Pipelock logs `target` and `total_bytes`** per tunnel.
- `compose/doc-tools.yml` lists `default` for the app-server, and its check refuses an app-server that loses `default`.

## Goals / Non-Goals

**Goals:**
- A route out of the app-server's namespace that does not depend on any process cooperating, which fails closed, including after Docker restarts a container on its own.
- No loss for what people use, except the two upstream gaps (Telegram, remote pi), which are refused or documented.
- Toggling the profile never recreates the vault.

**Non-Goals:**
- Limiting *which* public hosts agents reach (strict or "ask" mode), byte budgets, a provider-key broker, caller identity on the stack network: later changes.
- TLS interception: pipelock stays host-level.
- Confining `searxng`, `ddg-mcp` and `google-mcp`: they keep `default` and the routes they have today (the first two through the proxy variables, as today).

## Decisions

### Two internal networks, with membership fixed whatever the profile
A new overlay, `compose/networks.yml`, always merged, defines:
- `agents` (`internal: true`): the app-server, `lollo-vault`, `lollo-gmail-triggers`, `lollo-news-radar`, `lollo-browser`, `landing`, `searxng`, `ddg-mcp`, `google-mcp` and, with the profile, `lollo-pipelock`. Each also keeps `default`, except the app-server under the profile.
- `lettuce-ingress` (`internal: true`): only `cloudflared` and the app-server, so the tunnel reaches the BFF without `cloudflared` sharing a network with the sidecars.

The app-server is given `[default, agents, lettuce-ingress]` there. With the profile, `pipelock-proxy.yml` replaces that list with `!override [agents, lettuce-ingress]`. `doc-tools.yml` then lists only its own network for the app-server (no longer `default`) and is merged **after** `pipelock-proxy.yml`, so its network is added back on top of either list. `compose_env`'s merge order changes accordingly, and a `test_compose_env_` case asserts the rendered networks for the four combinations.

Membership does not depend on the profile, so `lolloctl profiles` adding or removing `lollo-pipelock` changes only the app-server's namespace, pipelock and News Radar's environment, never the vault's networks. The vault is recreated once, at the upgrade that adds `agents`.
- *Alternative:* `cloudflared` on `agents` instead of a second network. Rejected: it would give the tunnel a path to every sidecar's MCP port and keep the namespace on a network shared with a container that has its own route out.
- *Alternative:* add the sidecars to `agents` only with the profile. Rejected: every profile toggle would recreate, and lock, the vault.
- *Alternative:* a transparent gateway (routes or iptables set in the namespace by a `NET_ADMIN` helper). Rejected: it needs a privileged container in the agents' namespace, and an automatic restart of the app-server drops the rules (fail open). Internal networks fail closed.

These networks are new written overlay exceptions (networks on `cloudflared`, `searxng`, `ddg-mcp`, `google-mcp`, and the app-server leaving `default`), recorded in `compose/README.md`'s Rules with their reason and named in `CLAUDE.md`'s upstream directive.

### `lollo-pipelock` becomes the agents' instance; the browser gets `lollo-browser-pipelock`
The `lollo-pipelock` profile keeps its service, volume (`pipelock-data`, so the agents' existing receipt chain continues), listener name (`HTTPS_PROXY` and the `fetching-web-pages` skill unchanged) and image. It moves from `browser` to `agents` and keeps `default` as its way out, with `extra_hosts: host.docker.internal:host-gateway` (our service).

`compose/browser.yml` adds `lollo-browser-pipelock` behind the `lollo-browser` profile: the same image, on `browser` and `default`, its own volume `browser-pipelock-data`, the same hardening and `LOLLO_DENY_HOSTS`. The engine's proxy setting points at it. The `lollo-browser` profile still requires `lollo-pipelock`, now because a stack whose browser holds sign-ins should also have its agents confined; the refusal's message says so.
- *Alternative:* keep `lollo-pipelock` for the browser and name the agents' instance `lollo-egress`. Rejected: `searxng` and `ddg-mcp` sit on both `default` and `agents`, so an alias of the old name on `agents` would resolve two ways. A new name would change `HTTPS_PROXY`, the skill and the checks, and with the profile and no browser the old instance would run with no clients.
- *Alternative:* one instance with per-client policies. Rejected: Enterprise-only (see Context).

### One entrypoint, two roles
`pipelock/entrypoint.sh` reads `PIPELOCK_ROLE` (`agents` or `browser`; anything else exits 2). Both roles render the blocklist as today. Only `agents` renders `PIPELOCK_ALLOW_PRIVATE`, a comma-separated list lolloctl computes, into `trusted_domains` (names, `*.domain` for a `.domain` entry) and `ssrf.ip_allowlist` (CIDRs, `/32` or `/128` for an address). `browser` exits 2 if `PIPELOCK_ALLOW_PRIVATE` is set at all, and its rendered config never carries either key. `pipelock check` runs on the result before `exec`, as now. Pipelock's hot reload is not used: the list changes only through `up`.

### `PIPELOCK_DIRECT` becomes the private allow-list
`pipelock_direct` keeps reading `config.env`'s list and then the stack's. It now also accepts IPv4 and IPv6 CIDRs and strips an optional port (still accepted, so existing values keep working, and documented as not enforced). `compose_env` passes the result, with `host.docker.internal` first, as `PIPELOCK_ALLOW_PRIVATE` to `lollo-pipelock` only, never to `lollo-browser-pipelock`. `NO_PROXY` stops carrying `host.docker.internal` and these entries: from the namespace they are reachable only through the proxy. It keeps the in-stack names (`lollo-vault`, `lollo-gmail-triggers`, `lollo-news-radar`, `lollo-browser`, `landing`, `searxng`, `ddg-mcp`, `google-mcp`, `gotenberg`, `lollo-pipelock`, localhost).

### The agents' pipelock has no deny list, and does not scan its private destinations' answers
Found in review, after the first implementation. The BFF checks every Lettuce sign-in against `https://<team>.cloudflareaccess.com/cdn-cgi/access/certs` (`bff/src/auth/cf-access.ts`), and with the profile that request leaves through `lollo-pipelock`. So the agents' instance never gets `LOLLO_DENY_HOSTS`, and `check_pipelock` refuses it there. Agents hold no Access session to use those hosts with; the browser's instance keeps the list.

Pipelock also scans plain-HTTP answers its forward proxy relays, SSE streams included, and cuts a stream that matches a prompt-injection pattern (tested: a local model's reply quoting an injection arrived empty). So the agents' role writes its named private destinations and single addresses into `response_scanning.exempt_domains`; DLP on what is sent still applies, and ranges cannot be exempted (pipelock's list takes hosts).

### Proxy settings on the whole namespace
`pipelock-proxy.yml` gives the BFF and channel-gateway the same five proxy variables as the app-server, and channel-gateway `NODE_USE_ENV_PROXY=1` (Bun needs none). This widens the existing overlay exception from three upstream services to five; the reason goes in `compose/README.md`.

### SSH through a drop-in, as a convenience over the network boundary
A Compose `configs:` entry with inline `content` puts `/etc/ssh/ssh_config.d/lollo-egress.conf` in the app-server and the BFF, with the profile only:

```
Host *
  ProxyCommand nc -X connect -x lollo-pipelock:8888 %h %p
```

So `git push` over SSH and `ssh host` work unchanged, and each connection is a CONNECT tunnel pipelock records. The file is a convenience, not the boundary: root in the container could add an earlier drop-in or pass `-o ProxyCommand=none`, and then the connection simply has no route. In the BFF it does nothing until Lettuce ships `nc` there; with it, the remote pi worker works with no further change from lollo. The check reads the rendered content for both services.
- *Alternative:* `GIT_SSH_COMMAND` on the app-server. Rejected: it covers git only, not `ssh host`.
- *Alternative:* a bind-mounted file from the code. Rejected: in release mode the code is inside lolloctl's image, not a host path Docker can mount; `configs.content` needs no host path (Compose 2.23.1 or later; lolloctl already needs 2.24).

### News Radar through the proxy, keeping its own address check
`pipelock-proxy.yml` gives `lollo-news-radar` `NEWS_RADAR_PROXY=http://lollo-pipelock:8888` (the profile only). With it set, the `Fetcher` sends each request through an httpx proxy transport. Before each request it still resolves the host with its resolver and refuses a non-public address (`PublicOnlyBackend`'s rule), so News Radar stays public-only even though the agents' pipelock allows the operator's private list. Robots.txt, spacing, size caps and manual redirects are unchanged. Without the variable, today's direct `PublicTransport` is used.
- *Residual:* a name that rebinds between News Radar's check and pipelock's connect can reach a destination on the operator's private list. Agents can already reach those through `curl`, so nothing new is exposed.

### Telegram refused; remote pi documented
`profile_unmet` (or a sibling for conflicts) refuses `telegram` together with `lollo-pipelock`, with a message naming the tracking issue. `profiles` and `up` already call it before writing or starting. The remote pi worker's settings live in the BFF's own volume, which lolloctl does not read, so it is not detected: `docs/egress-firewall.md` and the release notes say it breaks until Lettuce's BFF image ships `netcat-openbsd`. One GitHub issue in lollo-rozzo tracks both, and names the upstream fixes (Lettuce: `nc` in the BFF image; letta-code: a proxy agent for grammy). Opening it is a task done after the person confirms its text.

### Checks
`check_stack` gains, with the profile (`check_pipelock`):
- The app-server's networks are exactly `agents` and `lettuce-ingress` (plus the doc-tools network with that profile), never `default` or another non-internal network.
- Both networks are internal.
- `lettuce-ingress` holds only `cloudflared` and the app-server.
- `agents` holds only the listed services.
- `lollo-pipelock` is on `agents` and `default`, not `browser`, and no service shares its namespace.
- The BFF and channel-gateway have the same proxy variables as the app-server.
- The SSH drop-in on the app-server and BFF has the expected content.
- `PIPELOCK_ROLE=agents`.

Whatever the profile: `check_browser` names `lollo-browser-pipelock` in place of `lollo-pipelock` (the network members, the deny list, the shared-namespace rule) and refuses a `PIPELOCK_ALLOW_PRIVATE` on it or a role other than `browser`. The `browser-pipelock-data` volume joins the single-owner volume rule. The doc-tools check requires `default` on the app-server only without the profile. Each rule gets a `test_check_*` test and a line in CONTRIBUTING's "What `check_stack` enforces".

### Status, receipts, backup
- `status` reads whether `lollo-pipelock` is running with the profile, and warns when it is not.
- `receipts <name> [--browser] [<file.html>]` picks the chain (`pipelock-data` by default).
- `backup` copies `browser-pipelock-data` read-only when it exists, and `restore` puts it back.
- `remove` deletes it with the stack (`compose down -v`), and its confirmation mentions the browser's receipts.

## Risks / Trade-offs

- [The agents' pipelock is down] → nothing leaves the stack, model calls included (accepted); `status` warns, and `restart: unless-stopped` brings it back.
- [A future Docker forwards external DNS for internal networks] → the acceptance run asserts no answer on every CI run and fails; the fallback is a `dns:` setting on the app-server pointing at no resolver, as a restricting overlay.
- [grammy or Bun change their proxy behaviour on an upgrade] → the upgrade checklist re-runs the spike's checks: Bun's `fetch` and `web-push` through the proxy, grammy still ignoring it (which keeps the refusal), `nc` with `-X` in the app-server, the `Include` line in both images.
- [Operators who SSH to LAN machines without a list] → their connections are refused after the upgrade. The release note, `docs/egress-firewall.md` and the skill's 403 guidance say to add the host or range to `PIPELOCK_DIRECT`; the refusal is a proxy error 403 that names pipelock.
- [Ports in `PIPELOCK_DIRECT` no longer limit anything] → documented. Today's direct route is not port-limited either, so nothing gets looser.
- [Pipelock sees only host names] → uploads to any public host still go out in the default policy, recorded. The docs say "the agents' only way out, recorded, host-level", never "boundary for data".
- [A non-HTTP, non-SSH client that cannot use a proxy] (a database on the internet, SMTP, UDP) → it stops working from the namespace. Documented; any TCP client that speaks HTTP CONNECT still works.
- [Merge order of `doc-tools.yml` and `pipelock-proxy.yml`] → asserted by `test_compose_env_` for every profile combination.
- [One more container per stack with the browser] → about the memory of one more pipelock; noted in the guide.

## Migration Plan

Ships in one release, ideally the same one as the audit's L1 network split, so the vault locks only once.
- **`up` after the upgrade** recreates the app-server's namespace, `cloudflared`, the helpers and the sidecars that join `agents` (the vault locks once), `lollo-pipelock`, and with the browser its services plus the new `lollo-browser-pipelock`. `pipelock-data` stays with the agents' instance, and the browser starts a new chain.
- **Stacks with `telegram` and `lollo-pipelock`:** `up` refuses until the operator drops one of the two profiles.
- **Release notes:** what is enforced, the `PIPELOCK_DIRECT` change (list LAN hosts, ports not enforced), Telegram and the remote pi worker, the vault relock, and that a stopped pipelock stops everything.
- **Rollback:** the previous release's overlays and images; the next `up` puts the app-server back on `default`. `browser-pipelock-data` is left behind, harmless, and `remove` deletes it.
