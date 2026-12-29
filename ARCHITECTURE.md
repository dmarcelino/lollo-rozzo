# Architecture

For developers of lollo-rozzo: what runs for one person, with every profile on, how the parts reach each other, and where each part lives in this repo. The same system in plain terms, for those who install and run it, is [docs/architecture.md](docs/architecture.md). Each person has a stack like this one: its own Compose project (`lollo-<name>`), Cloudflare Tunnel, two Cloudflare Access applications (three with Mini Apps) and state directory. Only the document tools' Gotenberg and volume are shared by the stacks of a host.

![One stack with every lollo profile on: its containers, networks, volumes and routes](docs/diagrams/lollo-rozzo-overview.svg)

An interactive version, [lollo-rozzo-overview.html](docs/diagrams/lollo-rozzo-overview.html), opens in a browser from a clone of this repo. Each folder's README has a narrower diagram of its own part.

## Hosts per stack
| Host | Access application | Tunnel routes it to |
|---|---|---|
| `<name>.<domain>` | Lettuce's (`CF_ACCESS_AUD`) | `app-server:8080`, the BFF's port in the app-server's network namespace, over `lettuce-ingress` |
| `<name>-lollo.<domain>` | the lollo's (`CF_LOLLO_AUD`) | `^/vault(/\|$)` to `lollo-vault:8000`, `^/gmail-triggers(/\|$)` to `lollo-gmail-triggers:8000`, `^/news-radar(/\|$)` to `lollo-news-radar:8000`, `^/code-server(/\|$)` to `lollo-code-server:8000`, `^/outlook(/\|$)` to `lollo-outlook:8000`, `^/browser(/\|$)` to `lollo-browser:8000`, `^/mini-apps(/\|$)` to `lollo-mini-apps:8001`, its owner pages (each only with its profile), `^/notifications(/\|$)` to `lollo-notifications:8000` (with `lollo-vault`, `lollo-browser`, `lollo-gmail-triggers`, `lollo-news-radar` or `lollo-mini-apps`), `^/(assets/[^/]+)?$` to `landing:8000` (with any of them); anything else gets a 404 |
| `<name>-apps.<domain>` (with `lollo-mini-apps`, made the first time the profile is on) | the apps host's (`CF_APPS_AUD`), with a policy of its own open to any Google sign-in, and to a one-time PIN when the account has that login method | `^/((a\|static)/.*)?$` to `lollo-mini-apps:8000` while the profile is on; anything else gets a 404 |

Lettuce's and the lollo's applications share the stack's Access policy, so `lolloctl users` changes who may sign in to both. The lollo's services accept only the lollo's tokens, never Lettuce's, which agents could catch inside the app-server's namespace. The apps host lets anyone with a Google account, or any email address with the one-time PIN, sign in: Mini Apps decides per app who may open it, its apps listener (8000) accepts only `CF_APPS_AUD`, and every other service refuses that audience. Its owner listener (8001) is a lollo page, on the lollo's audience and `ALLOWED_USERS`, and serves no app ([lib/README.md](lib/README.md#the-apps-host)). The routes are written by `cf_tunnel_configure` ([lib/cloudflare.sh](lib/cloudflare.sh)) from `PROFILE_ROUTES`, on `add` and on every `profiles` run. `/executor/v1/` and `/healthz` are never routed.

## Containers
| Service | From | Profile | Networks | Mounts |
|---|---|---|---|---|
| `cloudflared` | upstream | `cloudflared` (required) | `default`, `lettuce-ingress` | none |
| `app-server` | upstream | always | `agents`, `lettuce-ingress`, and `default` unless `lollo-pipelock` (then pipelock is its only way out); `lollo-doc-tools-<name>` with `lollo-doc-tools` | `state/letta-home`, `letta-data`, `workspaces`, `tools`, `task-logs` (its `TMPDIR` since Lettuce v0.50.2: background commands' output and subagent runs' logs), `purge-queue` (conversations to delete, removed as it starts); the doc-tools volume read-only with `lollo-doc-tools` |
| `bff` | upstream | always | the app-server's namespace | `google-policy`, `google-creds`, `bff-data`, `bff-auth`, `workspaces` (read-write since Lettuce v0.42, for the Files tab's delete), `task-logs` (read-write since Lettuce v0.50.2, for Runs -> subagent runs and its 14-day cleanup), `purge-queue` (where it queues a deleted conversation); `letta-home`, `whatsapp-auth` and the memory files read-only |
| `channel-gateway` | upstream | `telegram`, `slack`, `whatsapp` | the app-server's namespace | `letta-home`, `letta-data`, `workspaces`, `whatsapp-auth` |
| `searxng`, `ddg-mcp` | upstream | `search` | `default`, `agents` | none |
| `google-mcp` | upstream | `google` | `default`, `agents` | `google-policy` read-only, `google-creds` |
| `landing` | [landing/](landing/README.md) | any lollo page profile | `default`, `agents` | none |
| `lollo-vault` | [vault/](vault/README.md) | `lollo-vault` | `default`, `agents` | `vault-data` |
| `lollo-gmail-triggers` | [gmail-triggers/](gmail-triggers/README.md) | `lollo-gmail-triggers` | `default`, `agents` | `state/lollo/gmail-triggers`; `google-creds` and `google-policy` read-only |
| `lollo-news-radar` | [news-radar/](news-radar/README.md) | `lollo-news-radar` | `default`, `agents` | `news-radar-data` |
| `lollo-mini-apps` | [mini-apps/](mini-apps/README.md) | `lollo-mini-apps` | `default`, `agents` | `mini-apps-data` |
| `lollo-pipelock` | [pipelock/](pipelock/README.md) (`PIPELOCK_ROLE=agents`) | `lollo-pipelock` | `agents`, `default` | `pipelock-data` |
| `lollo-code-server` (the gate) | [code-server/](code-server/README.md) | `lollo-code-server` | `default` | `code-server-sock` read-only |
| `lollo-code-server-editor` | [code-server/editor/](code-server/README.md) | `lollo-code-server` | `code-exec` | `workspaces`, `code-server-data`, `code-exec-keys`, `code-server-sock` |
| `lollo-code-server-exec` (the shell) | [code-server/exec/](code-server/README.md) | `lollo-code-server` | `code-exec`, `code-egress` | `workspaces`, `tools`, `code-exec-keys` read-only |
| `lollo-outlook` | [outlook/](outlook/README.md) | `lollo-outlook` | `default`, `agents`, `outlook-signin` | `outlook-data` |
| `lollo-outlook-signin` | [outlook/signin/](outlook/signin/README.md) | `lollo-outlook` | `outlook-signin` | none (tmpfs `/tmp` only); the browser engine's seccomp profile |
| `lollo-browser` | [browser/service/](browser/README.md) | `lollo-browser` (needs `lollo-pipelock`) | `default`, `agents`, `browser` | `browser-data` |
| `lollo-browser-engine` | [browser/engine/](browser/README.md) | `lollo-browser` | `browser` | none (tmpfs `/tmp` only); our seccomp profile |
| `lollo-browser-pipelock` | [pipelock/](pipelock/README.md) (`PIPELOCK_ROLE=browser`) | `lollo-browser` | `browser`, `default` | `browser-pipelock-data` |
| `lollo-notifications` | [notifications/](notifications/README.md) | `lollo-vault`, `lollo-browser`, `lollo-gmail-triggers` or `lollo-news-radar` (none of its own) | `default` | `notifications-data` |
| `lollo-mail-screen` | [mail-screen/](mail-screen/README.md) | `lollo-gmail-triggers`, `lollo-outlook` (none of its own; no page, no route) | `default` | none (tmpfs `/tmp` only) |
| `gotenberg` (project `lollo_shared`, one per host) | [compose/shared/](compose/README.md) | `lollo-doc-tools` (on any stack) | its own internal network and the `lollo-doc-tools-<name>` of each stack with the profile | none |

`state/` is `stacks/<name>/state/` on the host. Every service runs with `no-new-privileges` and a memory cap ([compose/hardening.yml](compose/hardening.yml)); every container in the app-server's namespace, and every upstream helper on the stack network (`cloudflared`, `searxng`, `ddg-mcp`, `google-mcp`), drops `NET_RAW`; the lollo's services, the code editor, pipelock and the browser's engine are read-only with every capability dropped (the engine keeps Chromium's sandbox with a seccomp profile of ours, `browser/engine/seccomp.json`, instead of a capability). The code editor's shell is the exception: it is as strong as an agent, so it keeps Docker's default capabilities but `NET_RAW` and a writable root. [compose/README.md](compose/README.md) describes each overlay, and `lolloctl check` refuses a stack that departs from this table ([CONTRIBUTING.md](CONTRIBUTING.md#what-check_stack-enforces)).

## Networks
| Network | Internal | Members | Made by |
|---|---|---|---|
| `default` (one per stack) | no | every stack service (`lollo-mail-screen` on it alone, calling the operator's model from it, and `host.docker.internal` through its `extra_hosts`) but the editor, the shell, the browser's engine, the Outlook sign-in browser and, with `lollo-pipelock`, the app-server's namespace | Compose |
| `agents` | yes | the app-server's namespace and the services agents, the BFF and the executor call (`lollo-vault`, `lollo-gmail-triggers`, `lollo-news-radar`, `lollo-outlook`, `lollo-mini-apps`, `lollo-browser`, `landing`, `searxng`, `ddg-mcp`, `google-mcp`), and `lollo-pipelock`: with that profile, the namespace's only way out ([pipelock/README.md](pipelock/README.md#pipelock-is-the-agents-only-way-out-and-checks-hosts-only)) | Compose (`compose/networks.yml`) |
| `lettuce-ingress` | yes | `cloudflared` and the app-server only: the tunnel's way to the BFF | Compose (`compose/networks.yml`) |
| `browser` | yes | the browser's engine, `lollo-browser` and `lollo-browser-pipelock`: the engine's only way out is its own pipelock, which never reaches a private address and refuses every stack's Lettuce and lollo hosts and the Access team domain (`LOLLO_DENY_HOSTS`) | Compose |
| `outlook-signin` | yes | `lollo-outlook` and its sign-in browser, `lollo-outlook-signin`: the browser's only way out is `lollo-outlook`'s proxy, to Microsoft's hosts (the person's SharePoint and Microsoft Graph included, while SharePoint, and Teams or Planner, are on) and those the person allowed, never a private address; `lollo-outlook` answers nothing else from this network | Compose |
| `code-exec` | yes | the editor and the shell | Compose |
| `code-egress` | no | the shell: its only way out | Compose |
| `lollo-doc-tools-<name>` | yes | the app-server and Gotenberg (alias `gotenberg`) | lolloctl (`sync_doc_tools`) |
| `lollo_shared`'s `internal` | yes | Gotenberg | Compose, project `lollo_shared` |

## Volumes
| Volume | Mounted by | Notes |
|---|---|---|
| `vault-data` | `lollo-vault` | the encrypted vault; `backup` copies it read-only, `restore` puts it back |
| `news-radar-data` | `lollo-news-radar` | monitors, sources, items, reports; `backup` copies it read-only, `restore` puts it back |
| `outlook-data` | `lollo-outlook` | the sealed Outlook session (token and Microsoft cookies), SharePoint's sealed cookies while it is on, the sealed Graph token while Teams or Planner is on, the policy, the allowed sign-in hosts, and screening's settings, verdicts and withheld items; `backup` does not copy it |
| `mini-apps-data` | `lollo-mini-apps` | apps, versions, their data, sharing, access requests and data copies; `backup` copies it read-only, `restore` puts it back |
| `browser-data` | `lollo-browser` | kept sign-ins (per site), settings, hand-offs, audit log; never backed up, so sign-ins and settings are made again after a restore |
| `notifications-data` | `lollo-notifications` | every device's push subscription for the lollo's notifications; `backup` copies it read-only, `restore` puts it back |
| `pipelock-data` | `lollo-pipelock` | the agents' pipelock's receipt signing key and receipts; `backup` and `receipts` read it read-only, `receipts --prune` removes old sessions, `restore` puts it back |
| `browser-pipelock-data` | `lollo-browser-pipelock` | the browser's pipelock's receipt signing key and receipts; `backup` and `receipts --browser` read it read-only, `receipts --browser --prune` removes old sessions, `restore` puts it back |
| `google-creds`, `google-policy` | `bff`, `google-mcp`, `lollo-gmail-triggers` (read-only) | upstream's; never the app-server; `backup --with-google` copies them read-only, `restore` puts them back |
| `bff-data`, `bff-auth` | `bff` | upstream's |
| `code-server-data` | the editor | its settings and state |
| `code-exec-keys` | the editor (writes), the shell (read-only) | the SSH keys between them |
| `code-server-sock` | the editor, the gate (read-only) | the editor's Unix socket, its only listener |
| `lollo-doc-tools-<tag>` | every app-server, read-only | one per host, filled by lolloctl; not a Compose volume |

Named volumes of a stack are deleted with it by `lolloctl remove` (`compose down -v`). The host paths under `stacks/<name>/state/` are kept unless `--purge`.

## Who calls whom
| From | To | How |
|---|---|---|
| The BFF | the app-server | the only connection to agents; nothing else opens one or starts a turn |
| The BFF | `searxng`, `ddg-mcp` | backends of the agents' web search and page fetch |
| Agents (app-server) | `google-mcp` | MCP over HTTP, as Settings -> Google Workspace allows |
| Agents | `lollo-vault` | MCP at `http://lollo-vault:8000/mcp`; `vault-run` at `/redeem` |
| Agents | `lollo-news-radar` | MCP at `http://lollo-news-radar:8000/mcp` |
| Agents | `lollo-outlook` | MCP at `http://lollo-outlook:8000/mcp`; tools only, never the token |
| Agents | `lollo-mini-apps` | MCP at `http://lollo-mini-apps:8000/mcp`: create apps and save versions; no data, sharing or control |
| The person's browser (our shell page) | `lollo-mini-apps` | `/a/<id>/api`, the one way an app's data is reached: the app's sandboxed frame asks the shell by `postMessage`, and the shell calls it with the person's sign-in |
| Anyone signed in to the apps host | `lollo-mini-apps` | `/a/<id>/request`: asks for access; the same answer whether or not the app exists, and a notice to the owners through `lollo-notifications` only for a real one |
| Agents | `lollo-browser` | MCP at `http://lollo-browser:8000/mcp`; vault values piped into its typing tool with `vault-run`/`vault-fill` (it never calls the vault) |
| The app-server's namespace (agents, the BFF, channel-gateway) | `lollo-pipelock` | `HTTPS_PROXY`, the SSH drop-in's CONNECT tunnels and `/fetch` for scanned pages: with that profile its only way out, every connection recorded |
| Agents | Gotenberg | the PDF MCP, started per call from the doc-tools volume |
| The lollo executor (cron in the app-server) | `landing`, `lollo-gmail-triggers`, `lollo-news-radar` | `/executor/v1/` with `LOLLO_EXECUTOR_TOKEN`: the agent list, and the requests of Gmail triggers and News Radar, which it runs as `letta cron add --once` ([landing/executor/README.md](landing/executor/README.md)) |
| `lollo-gmail-triggers` | Gmail | read-only, with the token Settings -> Google stores |
| `lollo-gmail-triggers`, `lollo-outlook` | `lollo-mail-screen` | `/screen/v1/check` with the caller's own token (`SCREEN_TOKEN`), held only by it and the service, never by the app-server: one email in, a level and reason codes out, never text from the email ([mail-screen/README.md](mail-screen/README.md#rules)) |
| `lollo-mail-screen` | the operator's model | any OpenAI-compatible chat endpoint (`MAIL_SCREEN_URL`, `MAIL_SCREEN_MODEL`, the key from `.secrets/mail-screen-api-key`), called directly, never through pipelock: every email a caller screens goes there, with no tools |
| `lollo-vault`, `lollo-browser`, `lollo-gmail-triggers`, `lollo-news-radar`, `lollo-mini-apps` | `lollo-notifications` | `/notify/v1/send` with each sender's own token (`NOTIFY_TOKEN`), held only by it and the service, never by the app-server; the service then sends Web Push with the lollo's VAPID key ([notifications/README.md](notifications/README.md#rules)) |
| `lollo-browser` | the browser's engine | Playwright's WebSocket at a path made from `BROWSER_ENGINE_SECRET`, and the display (VNC), which it relays to the person's page at `/browser/` |
| The browser's engine | `lollo-browser-pipelock` | every request Chromium makes, loopback included: its only way out, so its pipelock refuses private addresses for it ([pipelock/README.md](pipelock/README.md#rules)) |
| `lollo-outlook` | `outlook.office.com` | Outlook REST v2.0 with the token of the person's sign-in; directly, never through pipelock |
| `lollo-outlook` | the person's `<tenant>.sharepoint.com` and `<tenant>-my.sharepoint.com` | SharePoint's classic REST API, `GET` only, with the cookies each host set; only while the person has SharePoint on, only the sites they listed; directly, never through pipelock |
| `lollo-outlook` | `graph.microsoft.com`, and Microsoft's search at `substrate.office.com` | the person's Teams chats and Planner plans, with the token Outlook's page sends there: for Teams `GET` to Graph, and at the level `self-messages` a message to the person's own chat and its unread mark; for Planner also creating, changing and deleting tasks, as far as the person's level; and for Teams one search `POST` with Outlook's own token; only while the person has Teams or Planner on; directly, never through pipelock |
| `lollo-outlook` | `lollo-outlook-signin` | DevTools at `ws://lollo-outlook-signin:9000/<OUTLOOK_SIGNIN_SECRET>`, only while a sign-in or a renewal runs: it takes the token and cookies, and relays the page to the person at `/outlook/` |
| `lollo-outlook-signin` | Microsoft's sign-in hosts, the person's two SharePoint hosts while SharePoint is on, `graph.microsoft.com` while Teams or Planner is on, and those the person allowed | through `lollo-outlook`'s proxy on port 8888 (CONNECT to port 443 only, public addresses only): its only way out |
| `lollo-news-radar` | public websites | the sources agents set up: public addresses only, robots.txt honoured (a feed's own URL excepted); through `lollo-pipelock` with that profile (`NEWS_RADAR_PROXY`) |
| The gate | the editor | the editor's Unix socket |
| The editor | the shell | SSH, for terminals and every git call |

## How a stack is assembled
Each stack runs as Compose project `lollo-<name>` with `--env-file stacks/<name>/stack.env`: Lettuce's own `upstream/<LETTUCE_REF>/docker/compose.yml` (both in the data directory, below), then this repo's overlays, merged in a fixed order by the `compose` wrapper. [compose/README.md](compose/README.md) lists each file in that order, when it is merged and what it does. While any stack has `lollo-doc-tools`, the host also runs the Compose project `lollo_shared` (one Gotenberg for every stack with the profile). [CONTRIBUTING.md](CONTRIBUTING.md) covers working on the repo.

## What lives where
| Path | What |
|---|---|
| `lolloctl`, [`lib/`](lib/README.md) | the CLI; [lib/DESIGN.md](lib/DESIGN.md) is how it is installed without a clone |
| [`release/`](release/README.md), `VERSION`, `REBUILD` | releases: the published images' list (`release/images`), their content tags, the lolloctl image and its wrapper; the version, and the date that rebuilds every image |
| `.github/workflows/` | `ci.yml`, every check, on each branch push; `publish.yml`, after `ci.yml` passes, a release on each `v*` tag on `main` or a `hotfix/*` branch, and a dev build (a `lolloctl` image tag) for each pull request; `renovate.yml`, Renovate on its schedule ([CONTRIBUTING.md](CONTRIBUTING.md#dependency-updates)) |
| `.github/renovate.json5` | what Renovate updates and what merges on its own |
| `compose/hardening.yml` | `no-new-privileges`, memory caps for every service, a pid cap on the app-server, no `NET_RAW` where agents run nor in the upstream helpers on the stack network, letta-code self-update off |
| `compose/multi.yml` | drops all published ports, so stacks never collide |
| `compose/networks.yml` | the internal `agents` and `lettuce-ingress` networks, which let the app-server's namespace leave `default` with `lollo-pipelock` |
| `compose/healthchecks.yml` | how often Docker runs each health check: rarely once a service is up |
| `compose/vault.yml`, [`vault/`](vault/README.md) | the optional vault (`lollo-vault` profile) and its source |
| `compose/gmail-triggers.yml`, [`gmail-triggers/`](gmail-triggers/README.md) | optional Gmail triggers (`lollo-gmail-triggers` profile) and their source |
| `compose/news-radar.yml`, [`news-radar/`](news-radar/README.md) | the optional News Radar (`lollo-news-radar` profile) and its source |
| `compose/mini-apps.yml`, [`mini-apps/`](mini-apps/README.md) | the optional Mini Apps (`lollo-mini-apps` profile), on the apps host with its owner pages under `/mini-apps/` on the lollo host, and its source |
| `compose/pipelock.yml`, `compose/pipelock-proxy.yml`, [`pipelock/`](pipelock/README.md) | the agents' egress proxy (`lollo-pipelock` profile), which makes it their only way out: the app-server's networks, the proxy settings, the SSH drop-in; and the image both pipelocks run |
| `compose/code-server.yml`, [`code-server/`](code-server/README.md) | the optional code editor (`lollo-code-server` profile): its gate, the editor's image and the shell's image |
| `compose/outlook.yml`, [`outlook/`](outlook/README.md) | the optional Outlook sidecar (`lollo-outlook` profile) and its source, and its sign-in browser ([`outlook/signin/`](outlook/signin/README.md)) |
| `compose/browser.yml`, [`browser/`](browser/README.md) | the optional agents' browser (`lollo-browser` profile): the engine (Chromium and its display), `lollo-browser` (the agents' tools and the person's page) and the browser's own pipelock, their internal network and volumes |
| `compose/notifications.yml`, [`notifications/`](notifications/README.md) | the lollo's notifications service (on with `lollo-vault`, `lollo-browser`, `lollo-gmail-triggers` or `lollo-news-radar`): the one sender of Web Push for them, and the page at `/notifications/` |
| `compose/mail-screen.yml`, [`mail-screen/`](mail-screen/README.md) | the mail screen (on with `lollo-gmail-triggers` or `lollo-outlook`, no page): turns one email into a level and reason codes for its callers, with fixed checks and the operator's model; detection, not a boundary |
| `compose/landing.yml`, [`landing/`](landing/README.md) | the lollo's landing page (on with `lollo-vault`, `lollo-gmail-triggers`, `lollo-news-radar`, `lollo-code-server`, `lollo-outlook` or `lollo-browser`) and the lollo executor ([landing/executor/](landing/executor/README.md)), which runs the requests of Gmail triggers and News Radar and sends the landing page the agent list |
| `compose/doc-tools.yml`, `compose/shared/gotenberg.yml`, [`doc-tools/`](doc-tools/README.md) | the optional Office and PDF tools (`lollo-doc-tools` profile): the app-server's mount and network, the host's shared Gotenberg, and the tools' image and PDF server |
| [`lollo-common/`](lollo-common/README.md) | code the ten lollo images share (sign-in checks, the executor API's checks, the mail screen's verdict shapes, page styles, icons) |
| [`agent-skills/`](agent-skills/README.md) | skills `lolloctl skills` installs for every agent of every stack |
| [`backup/`](backup/README.md) | the image `lolloctl backup` and `restore` copy with (it also fills the doc-tools volume) |
| `docs/` | the guides for users and admins, and [diagrams](docs/diagrams/) (archify: `.json` source, interactive `.html`, `.svg`) for every audience |
| `config.env.example` | template for `config.env` |
| `scripts/dns-preflight.sh` | compares two nameservers before and after moving a domain (`lolloctl dns-preflight`) |
| `scripts/doc-tools-e2e.sh`, `scripts/code-server-e2e.sh` | end-to-end runs of the document tools and the code editor against real images |
| `scripts/check-ci-gate.sh` | checks that CI's `ci-passed` job, the one check the `main` ruleset requires, waits for every other job |
| `scripts/check-doc-links.mjs` | checks the Markdown's relative links and anchors, and each folder README's agents' pointer |
| `scripts/renovate-post-upgrade.sh` | recomputes the hashes, tag commit and lock that go with a version Renovate moved |
| `tests/` | offline tests (`tests/run.sh`; docker, curl, dig, gh and secret-tool are stubbed), the sidecars' tests (`tests/run-sidecar.sh vault`, `tests/run-sidecar.sh gmail-triggers`, `tests/run-sidecar.sh news-radar`, `tests/run-sidecar.sh code-server`, `tests/run-sidecar.sh outlook`, `tests/run-sidecar.sh landing`, `tests/run-sidecar.sh doc-tools`, `tests/run-sidecar.sh browser`, `tests/run-sidecar.sh notifications`, `tests/run-sidecar.sh mini-apps`, `tests/run-sidecar.sh mail-screen`) and pipelock's (`tests/run-pipelock.sh`) |

Instance data lives in a data directory apart from the code: `~/lollo-rozzo` for a release install (or wherever its admin put it), the clone's untracked `data/` for a clone (`LOLLO_DATA` names another). [docs/operations.md](docs/operations.md#files-on-the-host) lists what is in it.

What each part does, and why it is built the way it is, is in its folder's README; how to use and run it, and its security model, in its guide under `docs/`. The design records of the larger features are next to their code: [code-server/DESIGN.md](code-server/DESIGN.md), [gmail-triggers/DESIGN.md](gmail-triggers/DESIGN.md), [landing/DESIGN.md](landing/DESIGN.md) (the lollo host), [news-radar/DESIGN.md](news-radar/DESIGN.md) and [outlook/DESIGN.md](outlook/DESIGN.md).
