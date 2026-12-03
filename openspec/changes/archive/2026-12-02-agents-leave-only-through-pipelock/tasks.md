# Tasks

## 1. Pipelock's two roles

- [x] 1.1 Make `pipelock/entrypoint.sh` read `PIPELOCK_ROLE` (`agents` or `browser`, anything else exits 2). For `agents`, validate `PIPELOCK_ALLOW_PRIVATE` (host names, `.domain` suffixes, IPv4/IPv6 addresses and CIDRs, at most 500) and render it into `trusted_domains` (`*.domain` for a suffix) and `ssrf.ip_allowlist` (`/32` or `/128` for an address). For `browser`, exit 2 if the variable is set at all. Keep the blocklist rendering and the `pipelock check` before `exec`. Verify with `shellcheck -x pipelock/entrypoint.sh`.
- [x] 1.2 Extend `tests/run-pipelock.sh` for both roles. Agents' role:
  - a listed host name, a listed CIDR address and `host.docker.internal` pass;
  - an unlisted private address gets a 403;
  - a CONNECT to port 22 of a witness is allowed and its receipt carries `total_bytes`;
  - a malformed `PIPELOCK_ALLOW_PRIVATE` stops it at start.

  Browser's role: the same private destinations get a 403, and any `PIPELOCK_ALLOW_PRIVATE` stops it at start. Both roles keep the deny list and the shipped blocklist. Verify by running `tests/run-pipelock.sh`.
- [x] 1.3 Update `pipelock/README.md`: files, the two roles, the rule "the browser's pipelock never gets an exception for private addresses" (replacing the `trusted_domains` rule), and the rules that now apply to the agents' instance. Verify with `node scripts/check-doc-links.mjs`.

## 2. The private allow-list in lolloctl

- [x] 2.1 Extend `pipelock_direct` in `lib/common.sh` to accept IPv4/IPv6 CIDRs, strip an optional port, and still refuse `*`, URLs and malformed ranges. Verify with `test_pipelock_direct_*` cases: a CIDR, an IPv6 address, `host:port` stripped, `.domain` kept, `10.0.0.0/33` and a URL refused.
- [x] 2.2 In `compose_env`, pass `PIPELOCK_ALLOW_PRIVATE` (`host.docker.internal`, then the list) with the profile, and stop appending `PIPELOCK_DIRECT` to `NO_PROXY`. Verify with a `test_compose_env_` case that the docker stub sees the variable and that a value in `stack.env` is ignored.
- [x] 2.3 Update the `PIPELOCK_DIRECT` comment in `config.env.example`, and `lib/README.md`: entries are private destinations allowed through pipelock, CIDRs accepted, ports not enforced. Verify with `node scripts/check-doc-links.mjs`.

## 3. The networks and the namespace's proxy settings

- [x] 3.1 Add `compose/networks.yml`, always merged:
  - `agents` (internal): the app-server, `lollo-vault`, `lollo-gmail-triggers`, `lollo-news-radar`, `lollo-browser`, `landing`, `searxng`, `ddg-mcp`, `google-mcp`;
  - `lettuce-ingress` (internal): `cloudflared` and the app-server;
  - every member keeps `default`.

  Verify with a real `docker compose config` render in `tests/run-egress-acceptance.sh` (10.1) that both networks are internal with these members (the CLI's tests stub Compose), and a `test_compose_` case for the file order.
- [x] 3.2 In `compose/pipelock-proxy.yml`:
  - `lollo-pipelock` on `agents` and `default`, with `PIPELOCK_ROLE=agents`, `PIPELOCK_ALLOW_PRIVATE` and `extra_hosts: host.docker.internal:host-gateway`;
  - the app-server's networks `!override [agents, lettuce-ingress]`;
  - the five proxy variables on the BFF and channel-gateway, and `NODE_USE_ENV_PROXY=1` on channel-gateway;
  - `NO_PROXY` without `host.docker.internal` and the direct entries;
  - the `lollo-egress.conf` SSH drop-in (`configs.content`) on the app-server and the BFF.

  Remove `lollo-pipelock` from the `browser` network in `compose/pipelock.yml`. (Done: the role, the allow-list, `extra_hosts` and the networks live in `compose/pipelock.yml`, with the service; the namespace's settings in `pipelock-proxy.yml`.)
- [x] 3.3 Make `compose/doc-tools.yml` list only its own network for the app-server, and merge it after `pipelock-proxy.yml` in `compose_env`. Verify with `test_compose_merges_doc_tools_after_the_proxy_overlay` (the order), and in `tests/run-egress-acceptance.sh` (10.1) a real render asserting the app-server's networks for the four combinations of `lollo-pipelock` and `lollo-doc-tools`, and the drop-in's content on the app-server and the BFF.
- [x] 3.4 Write the new overlay exceptions in `compose/README.md`'s Rules, each with its reason: networks on `cloudflared`, `searxng`, `ddg-mcp` and `google-mcp`; the app-server leaving `default`; proxy variables on five upstream services; the SSH drop-in. Update its diagram and the variables list. Verify with `node scripts/check-doc-links.mjs`.

## 4. The browser's own pipelock

- [x] 4.1 Add `lollo-browser-pipelock` to `compose/browser.yml` behind `lollo-browser`: the pipelock image, `PIPELOCK_ROLE=browser`, `LOLLO_DENY_HOSTS`, the `browser` and `default` networks, volume `browser-pipelock-data`, and the sidecar hardening. Point the engine's proxy at it. Update the `lollo-browser` profile's refusal message in `profile_unmet` (agents are confined whenever the browser runs). Verify with a `test_profiles_` case for the message.
- [x] 4.2 In `check_browser` and `check_stack`, name `lollo-browser-pipelock` for the browser network's members, the deny-list rule and the shared-namespace rule. Refuse a `PIPELOCK_ALLOW_PRIVATE` or a role other than `browser` on it, and add `browser-pipelock-data` to the single-owner volume rules. Verify with `test_check_browser_*` cases (allow-list passed, wrong role, `lollo-pipelock` on the browser network, the volume mounted elsewhere) and `tests/run.sh test_check_`.
- [x] 4.3 Update `tests/run-browser-acceptance.sh` to run the browser's pipelock in its role, and add a case: a page requesting an address listed for agents in `PIPELOCK_DIRECT` is refused. Verify by running `tests/run-browser-acceptance.sh`.
- [x] 4.4 Update `browser/README.md` (the engine's way out is `lollo-browser-pipelock`) and `docs/browser.md`. Verify with `node scripts/check-doc-links.mjs`.

## 5. Checks for the egress topology

- [x] 5.1 Extend `check_pipelock`:
  - the app-server's networks are exactly `agents` and `lettuce-ingress` (plus the doc-tools network with that profile);
  - both networks are internal;
  - `lettuce-ingress` holds only `cloudflared` and the app-server, and `agents` only the listed services;
  - `lollo-pipelock` is on `agents` and `default` with `PIPELOCK_ROLE=agents`, not on `browser`, and no service shares its namespace;
  - the BFF and channel-gateway have the app-server's proxy variables;
  - the app-server's and BFF's drop-in routes through `lollo-pipelock`.

  Verify with `test_check_pipelock_*` cases, one per refusal.
- [x] 5.2 Make the doc-tools check require `default` on the app-server only without `lollo-pipelock`. Verify with a `test_check_` case for each profile combination.
- [x] 5.3 Add the rules to CONTRIBUTING's "What `check_stack` enforces". Verify with `node scripts/check-doc-links.mjs`.

## 6. Telegram refused, remote pi documented

- [x] 6.1 Draft the GitHub issue for lollo-rozzo (Telegram and the remote pi worker under enforcement, and the two upstream fixes: `netcat-openbsd` in Lettuce's BFF image, a proxy agent for letta-code's grammy client). Show the text to the person, and open it with `gh issue create` only after they confirm. Verify that the issue URL exists.
- [x] 6.2 Refuse `telegram` with `lollo-pipelock` in `profile_unmet` (or a conflict sibling called by `profiles` and `up`), naming the issue URL. Verify with `test_profiles_` and `test_up_` cases: refused before anything is written or started, with the message.
- [x] 6.3 Document the Telegram refusal and the remote pi gap in `docs/egress-firewall.md` (and the Telegram line of the guide that covers channels, if any). Verify with `node scripts/check-doc-links.mjs`.

## 7. News Radar through the proxy

- [x] 7.1 Add `NEWS_RADAR_PROXY` to News Radar's settings. When it is set, have the `Fetcher` use an httpx proxy transport and resolve and refuse non-public addresses before each request; keep robots.txt, spacing, caps and manual redirects. Pass it from `compose/pipelock-proxy.yml`. Verify with pytest cases through `tests/run-sidecar.sh news-radar`:
  - requests go to the configured proxy;
  - a private address is refused before any request;
  - without the variable, `PublicTransport` is used.
- [x] 7.2 Update `news-radar/README.md` (fetcher, how it plugs in) and the News Radar directive's wording in `CLAUDE.md` if it changes. Verify with `node scripts/check-doc-links.mjs`.

## 8. Status, receipts, backup

- [x] 8.1 Make `status` report, for a stack with the profile, that agents leave only through pipelock, and warn when `lollo-pipelock` is not running. Verify with `test_status_` cases with the stub reporting the service running and stopped.
- [x] 8.2 Add `--browser` to `receipts` (the `browser-pipelock-data` chain). Make `backup` copy that volume read-only when it exists, `restore` put it back, and `remove`'s confirmation mention it. Verify with `test_receipts_`, `test_backup_`, `test_restore_` and `test_remove_` cases.
- [x] 8.3 Update the `receipts` usage line in `lolloctl`, `backup/README.md` and `docs/egress-firewall.md`'s receipts section. Verify with `node scripts/check-doc-links.mjs`.

## 9. Agents' guidance

- [x] 9.1 Update `agent-skills/fetching-web-pages/SKILL.md` and its README row:
  - an `ssh` or `nc` "Proxy error 403" is a pipelock refusal;
  - a LAN machine must be listed by the person in `PIPELOCK_DIRECT`, and the agent says so instead of trying another way;
  - the description triggers on that error too.

  Verify with `tests/run.sh test_skills_` and `node scripts/check-doc-links.mjs`.

## 10. Acceptance run

- [x] 10.1 Add `tests/run-egress-acceptance.sh`, built like `tests/run-pipelock.sh`: an internal `agents` network with the pipelock image in the agents' role, an app-server-image container on `agents` only with the proxy settings and the drop-in, and witnesses on the outer network. Assert:
  - `env -u HTTPS_PROXY curl` to the witness fails;
  - the witness's name gets no DNS answer;
  - `ssh` through the drop-in reaches a listed SSH witness (a banner server: no image both CI and the stack can rely on ships `sshd`) from pipelock's address, and to an unlisted one gets a proxy error 403;
  - a BFF-image container's Bun `fetch` and `web-push` reach the witness through the proxy.

  Verify by running it (Docker, no internet).
- [x] 10.2 Add its CI job to `.github/workflows/ci.yml` and to `ci-passed`'s `needs`. Add the script to the shellcheck command and to the Commands block in `CLAUDE.md` and CONTRIBUTING. Verify with `tests/run.sh test_ci_gate_` and the shellcheck command.

## 11. Architecture docs and directives

- [x] 11.1 Rewrite `docs/egress-firewall.md` and its diagram: what is enforced, recorded and host-level; `PIPELOCK_DIRECT`; SSH; Telegram and the remote pi worker; a stopped pipelock stops everything; non-HTTP, non-SSH clients. Update `ARCHITECTURE.md` (containers, networks, who calls whom), `docs/architecture.md` and the `lollo-rozzo-overview` diagram, and regenerate every diagram whose JSON source changed (`compose-up-workflow` from 3.4 included) to its HTML and SVG. Verify with `node scripts/check-doc-links.mjs`.
- [x] 11.2 Add to CONTRIBUTING's upstream seams and Lettuce upgrade checklist:
  - OpenBSD `nc -X` in the app-server;
  - the `ssh_config.d` `Include` in the app-server and BFF;
  - Bun's and `web-push`'s proxy support;
  - grammy still ignoring the proxy (which keeps the Telegram refusal);
  - `NODE_USE_ENV_PROXY` on channel-gateway.

  Verify with `node scripts/check-doc-links.mjs`.
- [x] 11.3 Update `CLAUDE.md`'s directives:
  - the overlay exceptions (networks, five services' proxy variables, the SSH drop-in);
  - pipelock no longer "advisory" for agents but host-level and recorded, with the browser on its own instance;
  - the docs rule's wording.

  Then run `tests/run.sh`, the shellcheck command, `tests/run-pipelock.sh`, `tests/run-browser-acceptance.sh`, `tests/run-egress-acceptance.sh`, `tests/run-sidecar.sh news-radar` and `node scripts/check-doc-links.mjs`, all passing.

## Workflow follow-up

- Live check on a throwaway stack on its own Colima VM, not beside live stacks:
  - `git push` over SSH works;
  - SSH to a listed LAN machine works;
  - the local model at `host.docker.internal` answers;
  - `env -u HTTPS_PROXY curl` fails;
  - Google connect and push notifications work;
  - `status` warns with pipelock stopped.
- Release notes: enforcement with the profile, the `PIPELOCK_DIRECT` change, Telegram and the remote pi worker, the vault's single relock (ship with the L1 network split if possible).
- Mark SEC-003 in `SECURITY_AUDIT.md`'s tracking as mitigated (recorded single exit), with strict mode, byte budgets and the provider-key broker as the remaining work.
- Archive the change after review.
