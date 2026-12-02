# Contributing to lollo-rozzo

This page is the starting point for working on lollo-rozzo itself: the CLI, the overlays, the lollo sidecars, the agent skills and the docs. To install and run it, start from the [README](README.md) and [docs/](docs/) instead.

The rules live in the developer docs: the cross-cutting ones on this page, and each folder's own in its README, under "Rules". [AGENTS.md](AGENTS.md) is the short version for coding agents: one-line directives that link back here.

## Setting up
- Linux with Docker Engine and Docker Compose >= 2.24, `bash`, `jq`, `curl`, `dig` and `openssl`, as for running it.
- [shellcheck](https://github.com/koalaman/shellcheck) at the version CI pins (`SHELLCHECK_VERSION` in `.github/workflows/ci.yml`): older releases report differently.
- Node 22 or newer for `node --test` on the host. The sidecars' tests run in Docker and need nothing else.
- No upstream clone is needed for the offline tests: `tests/run.sh` stubs Docker and Cloudflare.
- `./lolloctl` from a clone builds every image itself and keeps its instance in the clone's untracked `data/` (or the directory `LOLLO_DATA` names); it refuses a data directory a release runs ([lib/README.md](lib/README.md#code-and-data-are-apart)). Admins run released images instead; how a release is cut: [release/README.md](release/README.md#cutting-a-release).

## Relationship to upstream
lollo-rozzo composes [Lettuce](https://github.com/dmarchevsky/lettuce) and adds to it: one isolated stack per person, plus an opinionated set of extras (lollo sidecars, MCP servers, agent skills, CLI commands). Lettuce is not ours, and every departure from its design is something `lolloctl upgrade` can break. Six rules follow from that.

**1. Never modify Lettuce without an explicit request.** That covers the `upstream/` clone and the upstream repository: its code, issues and PRs. When a change would fit better upstream, say so, and stop there. *Breaking it:* patching `upstream/docker/compose.yml` to add a mount, instead of adding an overlay.

**2. Plug in only through supported seams.** Those are `stack.env`, Compose profiles, the overlays in `compose/`, Lettuce's Settings and `letta connect`, the shared MCP list, the skills directory, and `host.docker.internal`. A feature that needs Lettuce internals (undocumented files under `/root/.letta`, the BFF's routes, the app-server protocol) is redesigned, or it names that dependency in [Upstream seams](#upstream-seams), so every upgrade checks it. *Breaking it:* a sidecar that reads a file the BFF writes, without a row in that table.

**3. Overlays restrict, never redefine.** They may drop ports, drop capabilities, set `read_only` or cap resources. They don't replace an upstream service's image, entrypoint, command or internal environment. Two written exceptions exist, `compose/pipelock-proxy.yml` and `compose/doc-tools.yml`; another needs a written reason first ([compose/README.md](compose/README.md#rules)). *Breaking it:* setting the app-server's `entrypoint` in an overlay.

**4. No second way into an agent.** The BFF owns the only connection to the app-server. No `lolloctl` command or sidecar opens another or starts a turn; `compose exec` for files and read-only CLI calls is the limit. *Breaking it:* a sidecar that connects to the app-server to send an agent a message.
- **The one exception** is a lollo sidecar starting a turn through letta-code's own scheduler, by a request the lollo executor turns into `letta cron add --once`: it opens no connection, the scheduler fires the task on the BFF's connection, and agents get nothing new, since they can run `letta cron add` themselves. Two sidecars do this, each with its written reason:
  - Gmail triggers, for the rules the person made on its page, within each rule's hourly limit ([gmail-triggers/README.md](gmail-triggers/README.md#rules));
  - News Radar, at a monitor's schedule and only when something is new, within a daily cap per agent. Agents make these monitors, which gives them nothing `letta cron add` doesn't, and the person sees and deletes every one on its page ([news-radar/README.md](news-radar/README.md#rules)).
- **Six features bypass the BFF**, each with its own UI and Access check, all on the stack's lollo host (`<name>-lollo.<domain>`, under its own Access application):
  - the vault's `/vault/`;
  - `/gmail-triggers/`, because trigger rules must live where agents can't edit them (inside Lettuce, they could);
  - `/news-radar/`, because a person must be able to see and stop what agents set up without going through an agent;
  - `/code-server/`, the code editor, because a person needs the workspaces' files and a terminal from anywhere, which Lettuce has no UI for. It opens no connection to the app-server or the BFF and starts no turn, and its terminal is a separate container no stronger than an agent;
  - `/outlook/`, because the Outlook policy (levels, allowed recipients, shared mailboxes) and the Microsoft token must live where agents can't edit or read them (inside Lettuce, they could). It opens no connection to the app-server or the BFF and starts no turn; agents reach it only through its MCP tools ([outlook/README.md](outlook/README.md#rules));
  - `/browser/`, the agents' browser, because a person must see and control what agents do with their accounts and money (the live view and take-over, hand-offs, per-site settings, kept sign-ins and the audit log) without going through an agent ([browser/README.md](browser/README.md#rules)). It opens no connection to the app-server or the BFF and starts no turn; agents reach the browser only through its MCP endpoint, `http://lollo-browser:8000/mcp`, outside the tunnelled prefix.

  The lollo host's root, the landing page linking to them, belongs to the `landing` service: behind the same Access check, it reads the agent list the executor sends and opens no connection to Lettuce. `/notifications/` belongs to `lollo-notifications`, which runs whenever one of its senders (the vault, the browser, Gmail triggers, News Radar) does: a person turns notifications on there once per device, and the senders hand it their notices over the stack network, each with its own token ([notifications/README.md](notifications/README.md#rules)). It opens no connection to the app-server or the BFF and starts no turn. Another bypass, or another sidecar starting turns through the scheduler, needs a written reason here first. Lollo sidecars go under `/<sidecar>/` on the lollo host, never on Lettuce's.

**5. Don't write into what Lettuce manages.** Its settings, MCP list, agent memory and workspaces are Lettuce's. Use its own mechanism where one exists; where we must write, own a namespace, as `skills` does with its manifest ([agent-skills/README.md](agent-skills/README.md#rules)). The one write into the MCP list is `lolloctl mcp`, since there is no supported way to set it across stacks: it owns exactly five kinds of entries ([lib/README.md](lib/README.md#mcp-registers-the-document-tools-the-vault-news-radar-outlook-and-the-browser-once-per-stack-and-only-those)). Never turn an upstream feature on by editing its files: a feature is on when its profile and its Settings switch are. *Breaking it:* editing Lettuce's settings file to turn Google on.

**6. Keep upstream's defences on.**
- Keep its auth settings at their strictest, and never disable a boot check.
- Nothing secret goes under `stacks/<name>/state/`: agent shells mount it read-write, as root.
- Don't shorten the BFF's `stop_grace_period`, which lets in-flight turns drain on a redeploy.
- Give new profiles names upstream is unlikely to claim. Upstream matches profile tokens exactly, so a shared name would turn on both; ours all start with `lollo-`.
- Move upstream's version only with `lolloctl upgrade <tag>`: Lettuce tags pin the letta-code server version the UI was compiled against.

### Upstream seams
These are the Lettuce internals lollo-rozzo depends on today ("named today"). A new one adds a row. Each folder README's "Upstream seams" section has the detail.

| Seam | What we rely on | Details |
|---|---|---|
| `cmd_shell` | letta-code's memory path, `$LETTA_LOCAL_BACKEND_DIR/memfs/$AGENT_ID/memory` | [lib/](lib/README.md#upstream-seams) |
| `toolbox` | the app-server image layout, `/opt/claude-code/bin`, and the image's `bash`, `find` and `git` for its workspace scan | [lib/](lib/README.md#upstream-seams) |
| `google_redirect_uri` | the BFF route `/api/google/oauth/callback` | [lib/](lib/README.md#upstream-seams) |
| `find_agent` | the JSON shape of `letta agents list` (`.items[]`) | [lib/](lib/README.md#upstream-seams) |
| `check_stack`, the overlays | upstream's service names, the volumes `google-creds` and `google-policy`, and `network_mode: service:app-server` for the BFF and channel-gateway | [compose/](compose/README.md#upstream-seams) |
| `compose/pipelock-proxy.yml` | who follows `HTTPS_PROXY`: letta-code's Node follows it with `NODE_USE_ENV_PROXY=1` from 22.21 (22.23 since v0.42.3), so its own traffic, the model provider's included, goes through pipelock; the executor's cron line unsets the variable. searxng and ddg-mcp follow it only because their clients trust the environment. `NO_PROXY` is a hand-kept list of the services agents and the executor call inside the stack | [pipelock/](pipelock/README.md#upstream-seams) |
| the lollo executor | `letta cron add` with `--name=`, `--description=`, `--prompt=`, `--at=in 1m`, `--once`, `--agent=`, `--conversation=` with `new`, `default` or a conversation id (the `=` form, since letta-code's strict `parseArgs` misreads a value starting with `-`) and its JSON output (`.id`); `letta agents list` (`.items[]`); the scheduler picking up a changed task file without a restart; the app-server entrypoint copying `/root/.letta/system-cron` to `/etc/cron.d`, and the BFF listing that folder in the Tasks tab (since v0.26); the image's `/usr/local/bin/agent-env` | [landing/](landing/README.md#upstream-seams), [executor](landing/executor/README.md) |
| `lolloctl mcp` | the shared MCP list's file, `/root/.letta/mcp-home/.letta/settings.json`, and its shape; the BFF rendering it whole and reading it from disk before every change, and since v0.50.0 moving any header in it to its own `bff-data` on every connect (our entries carry none); the `mcp-servers` skill's description, which the BFF renders from the list only on a Settings -> MCP save and on every connect (`ensureMcpServers`), hence the BFF restart | [lib/](lib/README.md#upstream-seams) |
| doc-tools | how `letta mcp call` runs a stdio server (per call, in the agent's cwd, a fixed environment, stdin closed then SIGTERM then SIGKILL, stderr piped and never read, 60 s per request; a bare `tools`/`search` starts every server); the `mcp-servers` skill wrapper `/root/.letta/skills/mcp-servers/scripts/mcp.sh`; workspaces at `/work/<agent-id>`; `/opt/lollo-doc-tools` free in the app-server image, glibc >= 2.28 and system ICU, a `/tmp` that allows exec | [doc-tools/](doc-tools/README.md#upstream-seams) |
| News Radar and its skill | News Radar's `http` entry in the MCP list; the 120 s Lettuce's MCP bridge gives a tool call; through the executor, what Gmail triggers rely on (above), and `letta cron add --conversation=<id>` reporting into one conversation; letta-code giving the agent's shell its conversation id as `$LETTA_CONVERSATION_ID` (the skill passes it as `set_up_in`); the `mcp-servers` skill wrapper and its `--args`/`--args-file` | [news-radar/](news-radar/README.md#upstream-seams) |
| the vault and its skill | the vault's `http` entry in the MCP list; letta-code telling the agent when a background command finishes, which is how an agent waiting for an approval gets a new turn, and giving a background command no time limit unless one is set (`vault-wait` waits in one for up to 12 minutes; the `pending` reply and the skills name the Bash tool's `run_in_background: true` parameter); `letta mcp call <tool> --args-file -` reading the arguments from stdin and exiting 2 when the tool reports an error (the skill's MCP-arguments recipe pipes `vault-fill` into it, under `bash` for `pipefail`); `MAX_WAIT_SECONDS` below the MCP bridge's 120 s | [vault/](vault/README.md#upstream-seams), [agent-skills/](agent-skills/README.md#upstream-seams) |
| the browser and its skill | the browser's `http` entry in the MCP list; the 120 s Lettuce's MCP bridge gives a tool call (the hand-off wait stays below it); letta-code telling the agent when a background command finishes, which is how an agent waiting for a hand-off gets a new turn; `letta mcp call <tool> --args-file -` reading the arguments from stdin, which is how `vault-run` and `vault-fill` pipe a value into the typing tool; what Lettuce's MCP bridge does with an image part (since v0.50.1 `textOfResult` carries up to four PNG, JPEG, WebP or GIF images of up to 5 MB each, `mcp_call` saves them under `mcp/` in the agent's workspace and the chat shows them; before, an image became `[image content omitted]`, which the screenshot result's `show` still covers for any client that drops it); the app-server's `/tmp` being the container's own, where `browser-screenshot --for-me` writes (not `TMPDIR`, which since v0.50.2 is `/var/lettuce/task-logs`, bind-mounted from `state/task-logs`); `letta mcp call` printing the `CallToolResult` as JSON on stdout with image parts as `{type, data, mimeType}`, warnings on stderr and exit 2 on a tool error (`browser-screenshot` reads it); letta-code's Read tool showing an image to the model, and Lettuce's chat showing a Markdown image whose path is in the agent's workspace (`markdownImageTarget`) | [browser/](browser/README.md#upstream-seams), [agent-skills/](agent-skills/README.md#upstream-seams) |
| skills and `backup` | the global skills directory `/root/.letta/skills`, and the BFF rewriting upstream's `docker/agent-skills` there on every connect; the app-server's `TMPDIR` at `state/task-logs`, which `backup` leaves out | [agent-skills/](agent-skills/README.md#upstream-seams), [backup/](backup/README.md#upstream-seams) |
| Gmail triggers | the Google files the BFF writes on the `google-policy` and `google-creds` volumes; letta-code giving the agent's shell its conversation id as `$LETTA_CONVERSATION_ID`, which the trigger form tells people to ask the agent for when a trigger runs in a specific conversation | [gmail-triggers/](gmail-triggers/README.md#upstream-seams) |
| `app_server_image`, `upstream_image_ns`, `fetch_upstream` | the app-server's image named `${LETTA_IMAGE_NS}lettuce-app-server:<release tag>`, `LETTA_IMAGE_NS` as upstream's pull-or-build switch, its images at `ghcr.io/<owner>/`, and GitHub's tag archives | [lib/](lib/README.md#upstream-seams) |
| Outlook | its `http` entry in the MCP list; `HTTP_TIMEOUT_SECONDS` below the MCP bridge's 120 s | [outlook/](outlook/README.md#upstream-seams) |
| `lollo-code-server-exec` | built `FROM` the app-server's image: Debian with `apt`, `bash` as root's shell, the image `ENV` pointing `PATH`, `NPM_CONFIG_PREFIX`, `CARGO_HOME`, `GOBIN` and the `UV_*` variables at `/opt/agent-tools`, `/usr/local/bin/agent-env` reading PID 1's environment; the workspaces and tools mounted as the app-server mounts them | [code-server/](code-server/README.md#upstream-seams) |
| the landing page's agent links | code-server's `?folder=` query and the workspaces at `/work/<agent-id>` | [landing/](landing/README.md#upstream-seams) |

### Upgrading `LETTUCE_REF`
`lolloctl upgrade <tag>` downloads the new tag, but only a person can check the seams. A release's tested tag is `config.env.example`'s `LETTUCE_REF`, which `publish.yml` writes into `RELEASE`, so moving it there is what moves released installs (through `self-upgrade`). Renovate proposes each new tag there ([Dependency updates](#dependency-updates)), and every one waits in its PR for this list, patch tags included: Lettuce defines the isolation every stack relies on. For each new tag:
1. Read the diff of upstream's `docker/compose.yml` between the two tags: a new service, mount, capability, privilege, network or environment variable may need a `check_stack` rule or an overlay change before it ships.
2. Read Lettuce's release notes and changelog for anything the table above names.
3. Check each row against the new tag, starting with the ones its notes touch.
4. Run `node --version` in an app-server. From 22.21 letta-code's own traffic goes through pipelock too: check that `NO_PROXY` still covers what it calls inside the stack ([pipelock/README.md](pipelock/README.md#upstream-seams)).
5. Check that a background Bash command still runs with no time limit when the agent sets none, and that letta-code's Bash tool still calls the flag `run_in_background`: `vault-wait` relies on the first, and the vault's `pending` reply and the skills name the second ([vault/README.md](vault/README.md#upstream-seams)).
6. Check what `lolloctl audit` assumes still holds: the MCP list at `MCP_SETTINGS`, the entrypoint copying `system-cron` to `/etc/cron.d`, the BFF's own skill still being `mcp-servers` (`MCP_SKILL_NAME`, `AUDIT_BFF_SKILLS`), and letta-code installed under `/usr/local/lib` (`readlink -f "$(command -v letta)"` in an app-server; not `npm root -g`, which names the agents' `/opt/agent-tools`), which `AUDIT_SENSITIVE` covers ([lib/README.md](lib/README.md#the-runtime-audit-reads-the-state-from-outside-the-agents-reach-and-only-reports)).
7. Run every test (below), and `scripts/doc-tools-e2e.sh` and `scripts/code-server-e2e.sh --browser` against the new app-server image.
8. Update the table and the folder READMEs for whatever changed.

## What `check_stack` enforces
`check_stack` (`lib/common.sh`) gates every `up`. It reads `stack.env`, renders the merged config and refuses an unsafe stack, saying which rule it broke. `cmd_profiles` runs it with `--profiles NEW` on every stack before writing a new list. Like every check, it runs at `up`: a container Docker restarts on its own (a daemon restart, a reboot) is not re-checked.

Three helpers recur:
- `check_hardened` refuses a service that is not `read_only`, lacks `cap_drop: [ALL]`, is `privileged`, or has `cap_add`, `network_mode`, `pid`, `ipc`, `volumes_from` or `devices`;
- `check_sidecar` is `check_hardened` plus no host mount;
- `check_isolated` refuses `privileged`, `cap_add`, `network_mode`, `pid`, `ipc`, `volumes_from` and devices, for a container that must keep capabilities.

`volume_users` is the shared "who mounts this volume" helper.

### Every stack
| It refuses | Why |
|---|---|
| `stack.env` not mode 600 | it holds the stack's secrets |
| any `DEV_BYPASS_*` | it bypasses Access |
| required keys empty, or a short `SESSION_SECRET` | the stack would start insecure |
| `COMPOSE_PROFILES` without `cloudflared`, or different from `config.env` `PROFILES` | all stacks share one app-server image, built for that list |
| any published port in the rendered config | the host publishes nothing; cloudflared connects outbound |
| `DISABLE_AUTOUPDATER` other than `1` on the app-server or channel-gateway | letta-code would reinstall itself over the pinned version |
| the app-server, or any service with `network_mode: service:app-server`, keeping `NET_RAW` | agents could capture the Access JWT cloudflared sends the BFF ([vault/README.md](vault/README.md#rules)) |
| `cloudflared`, `searxng`, `ddg-mcp` or `google-mcp` keeping `NET_RAW` (each only when rendered) | a compromised helper could capture the plain HTTP on the stack network: Access JWTs, the vault passphrase, redeemed values |
| `vault-data` mounted by anything but `lollo-vault`, `pipelock-data` by anything but `lollo-pipelock`, `news-radar-data` by anything but `lollo-news-radar`, `outlook-data` by anything but `lollo-outlook`, `browser-data` by anything but `lollo-browser`, `notifications-data` by anything but `lollo-notifications`, `google-creds` by anything but `bff`, `google-mcp` and `lollo-gmail-triggers` | these volumes outlive their profile, so the rule holds whatever the profiles |
| a `volumes_from` naming `lollo-gmail-triggers`, `lollo-vault`, `lollo-pipelock`, `lollo-news-radar`, `lollo-outlook`, `lollo-browser`, `lollo-notifications`, or a service that mounts `google-creds`, `vault-data`, `pipelock-data`, `news-radar-data`, `outlook-data`, `browser-data` or `notifications-data` | it would copy their mounts |
| an empty `LOLLO_VAPID_*`; a `NOTIFY_TOKEN_VAULT` or `NOTIFY_TOKEN_BROWSER` that is not 64 lowercase hex characters, equal to the other or to `LOLLO_EXECUTOR_TOKEN`; a sender's token anywhere in the rendered config of a service but `lollo-notifications` and that sender (the app-server, the BFF, `landing`, the other sender...), or `LOLLO_VAPID_PRIVATE_KEY` anywhere but `lollo-notifications` (`check_notify_secrets`) | `up` makes them whatever the profiles, so a sender turned on later finds its token; a token another service holds lets it send as that sender ([notifications/README.md](notifications/README.md#rules)) |
| any service but `lollo-browser-engine`, `lollo-browser` and `lollo-pipelock` on the `browser` network (by its key or its name), or sharing the network namespace of either browser service or of `lollo-pipelock` (`service:` or `container:`) | the engine loads hostile pages, and its network leads only to pipelock ([compose/README.md](compose/README.md#the-browsers-engine-has-one-way-out)); `lollo-pipelock` joins it whatever the profiles |
| a lollo service on another Access audience or origin (`check_lollo_audience`) | [landing/README.md](landing/README.md#rules) |
| the code editor's volumes or namespaces shared, or the tools' volume or an image mount anywhere but the app-server | [code-server/](code-server/README.md#what-check_code_server-refuses), [doc-tools/](doc-tools/README.md#rules) |
| a profile whose dependency is off (`profile_unmet`: `lollo-gmail-triggers` needs `google`, `lollo-browser` needs `lollo-pipelock`) | `profiles` checks it before writing too |

### Per profile
| Profile | It refuses | Details |
|---|---|---|
| `lollo-vault` | a `lollo-vault` service that is missing, not hardened (`check_hardened`) or with a host mount (`check_sidecar`) | [vault/](vault/README.md#rules) |
| `lollo-pipelock` | a `lollo-pipelock` service that is missing, not hardened or with a host mount; an app-server whose `HTTPS_PROXY`, `https_proxy`, `HTTP_PROXY` or `http_proxy` is not `http://lollo-pipelock:8888`, or whose `NO_PROXY` or `no_proxy` lacks `lollo-vault`, `lollo-gmail-triggers`, `lollo-news-radar`, `lollo-outlook`, `lollo-browser` or `landing` (`check_pipelock`) | [pipelock/](pipelock/README.md#rules) |
| any lollo page (`lollo-vault`, `lollo-gmail-triggers`, `lollo-news-radar`, `lollo-code-server`, `lollo-outlook`, `lollo-browser`) | `check_landing` | [landing/](landing/README.md#what-check_landing-refuses) |
| a sender (`lollo-vault`, `lollo-browser`) | `check_notifications`: a `lollo-notifications` service that is missing, not a hardened sidecar, without `no-new-privileges` or its memory and process limits, on a network but `default`, mounting anything but `notifications-data` at `/data`, or given `COMPOSE_PROFILES`, `LOLLO_PROFILES` or `NOTIFY_TOKEN_NOTIFICATIONS` (a reserved sender name) | [notifications/](notifications/README.md#rules) |
| `lollo-gmail-triggers` | `check_gmail_triggers` | [gmail-triggers/](gmail-triggers/README.md#what-check_gmail_triggers-refuses) |
| `lollo-news-radar` | `check_news_radar` | [news-radar/](news-radar/README.md#how-it-plugs-in) |
| `lollo-doc-tools` | `check_doc_tools`, and `check_gotenberg` before Gotenberg starts | [doc-tools/](doc-tools/README.md#what-check_stack-refuses) |
| `lollo-code-server` | `check_code_server` | [code-server/](code-server/README.md#what-check_code_server-refuses) |
| `lollo-outlook` | `check_outlook` | [outlook/](outlook/README.md#what-check_outlook-refuses) |
| `lollo-browser` | a malformed `BROWSER_ENGINE_SECRET`; `check_browser`: either service missing, not a hardened sidecar, without `no-new-privileges` or its memory and process limits; the engine with any volume, a network but `browser`, a seccomp profile other than `${LOLLO_HOME}/browser/engine/seccomp.json` (or that file missing), anything `unconfined` or `disable`d in `security_opt`, a root user, or a switch that turns Chromium's sandbox off (`--no-sandbox`...) in its command, entrypoint or environment; `lollo-browser` on networks other than `default` and `browser` or mounting anything but `browser-data` at `/data`; the `browser` network not internal, or its members other than exactly the engine, `lollo-browser` and `lollo-pipelock`; `lollo-pipelock` or the engine without the stack's own Lettuce host, lollo host and Access team domain in `LOLLO_DENY_HOSTS` | [compose/](compose/README.md#the-browsers-engine-has-one-way-out) |

### Adding a rule
1. Add the check to `check_stack` or its `check_*` helper in `lib/common.sh`.
2. Add a `test_check_*` test: render a config with the feature's helper, break it with `config_edit` or `*_refused FILTER MESSAGE`, and assert the refusal ([tests/README.md](tests/README.md#per-feature)).
3. Document it: a row above, or the folder README's "Rules" for a profile's own check.
4. Add a directive to [AGENTS.md](AGENTS.md) when an agent's change could break it.

Two rules hold whatever the profiles: in release mode every published lollo service runs the image `RELEASE` names, and the code editor's shell builds `FROM` the app-server's image as the render names it (`check_images`, [lib/README.md](lib/README.md#release-mode-is-a-file-not-a-setting)).

## Adding a lollo sidecar
A new page on the lollo host, `lollo-<page>` at `/<page>/`. Each step is a rule somewhere; this list gathers them.
1. **The service:** a folder with the app, a `Dockerfile` with a `test` stage, and the `lollo-common` build context ([lollo-common/README.md](lollo-common/README.md#how-it-plugs-in)). Use `lollo_common.auth` for every page (Access JWT, Fetch Metadata, CSRF, COOP).
2. **The overlay:** `compose/<name>.yml`, merged for every stack (add it to the `compose` wrapper's list), the service behind its own `lollo-<page>` profile, hardened, with `CF_ACCESS_AUD: ${CF_LOLLO_AUD}` and `PUBLIC_ORIGIN: ${LOLLO_ORIGIN}`. Don't pass it `COMPOSE_PROFILES` or `LOLLO_PROFILES` ([lib/README.md](lib/README.md#tunnel-routes-follow-the-profiles)). Its build contexts are `${LOLLO_HOME}/<folder>` and its image is `${LOLLO_IMAGE_<NAME>:-lollo-<name>:local}`, with a line in [release/images](release/README.md#files) and a `.dockerignore` for caches, so a release publishes it and runs the published image ([compose/README.md](compose/README.md)).
3. **The route:** a `PROFILE_ROUTES` row in `lib/cloudflare.sh` (profile `lollo-<page>` with its page at `/<page>/`, which a test checks), the profile in `compose/landing.yml`'s list (a test checks they match), and an entry in `LABELS` (`landing/src/lollo_landing/`).
4. **Checks:** a `check_<name>` for its hardening, mounts and networks, and its tests; `check_lollo_audience` picks it up from `PROFILE_ROUTES`.
5. **Pipelock:** if agents or the executor call it inside the stack, add it to `NO_PROXY` in `compose/pipelock-proxy.yml`, or pipelock refuses its private address. If what passes between it and the app-server must never reach pipelock (secret values, as with the vault, or a token, as with the executor's), also add it to the names `check_pipelock` requires in `NO_PROXY`.
6. **An endpoint agents call:** keep it outside the tunnelled `/<page>/` prefix, so the tunnel never routes it, and refuse an `Origin` header and Cloudflare's tunnel headers, as the vault's `/mcp` and `/redeem` and the executor API (`guard`) do. Agents are root in the app-server, so such an endpoint authenticates nothing about them; approval, if any, happens on the page. Registering it in Settings -> MCP makes `mcp` own another kind of entry, as the vault's, News Radar's, Outlook's and the browser's do: that changes [its rule](lib/README.md#mcp-registers-the-document-tools-the-vault-news-radar-outlook-and-the-browser-once-per-stack-and-only-those) and rule 5 above.
7. **Storage:** a named volume outlives its profile, so add whatever-the-profiles rules to `check_stack` (only this service mounts it, no `volumes_from` reaches it; `volume_users`), and decide whether `backup` copies it, and if so add it to `BACKUP_VOLUMES` with its owner, which `backup` and `restore` both read (today: the vault, pipelock, News Radar, the notification subscriptions, and Lettuce's Google volumes behind `--with-google`; never Outlook's, which holds the Microsoft token, nor the browser's, which holds live sign-ins). Prefer no host path. If it needs one, it must sit outside everything the app-server mounts (never inside `letta-home`, which agents can write), get symlink checks like `check_gmail_triggers`'s, and stay out of `$LETTA_STATE_DIR/lollo`, where `check_gmail_triggers` refuses any service but Gmail triggers.
8. **The agent list:** if the page needs the agents' names, it answers the executor's status like `landing` does (`AgentAsks`), and `executor_wanted` must include its profile ([landing/executor/README.md](landing/executor/README.md)).
9. **Upstream:** if it starts turns or bypasses the BFF, write the reason under [Relationship to upstream](#relationship-to-upstream) first. If it relies on a Lettuce internal, add a row to [Upstream seams](#upstream-seams).
10. **Tests:** `tests/run-sidecar.sh` support and a job in the CI matrix (`.github/workflows/ci.yml`).
11. **Notifications:** a sidecar that notifies the person sends through `lollo-notifications` with the `lollo_common.notify` client and a token of its own: a source in `NOTIFY_SOURCES` (`lib/common.sh`, which makes its `NOTIFY_TOKEN_<SOURCE>` and keeps it out of every other service), its profile in `compose/notifications.yml`'s list and in `SENDERS` (`landing/src/lollo_landing/app.py`; tests check all three match), `NOTIFY_TOKEN: ${NOTIFY_TOKEN_<SOURCE>:-}` in its overlay and the token in the service's ([notifications/README.md](notifications/README.md#rules)). Never keys or subscriptions of its own.
12. **Docs:** a guide in `docs/` ("Using it", "Running it", "Security model"), a row in the README's extras table and in `docs/operations.md`'s optional features, the folder README with its "Rules", and a flow diagram ([Writing docs](#writing-docs)). The lollo page profiles are also listed by hand in [landing/README.md](landing/README.md#what-check_landing-refuses), the per-profile table above, `compose/README.md`, ARCHITECTURE.md and docs/architecture.md: add the new one to each.

## Where things are
- **[ARCHITECTURE.md](ARCHITECTURE.md):** the whole stack: containers, networks, volumes, routes, who calls whom, how a stack is assembled, and a map of the repo.
- **One README per folder**, each with its files, how it plugs in, its rules, how to build and test it, and the upstream behaviour it depends on:

  | Folder | What |
  |---|---|
  | [lib/](lib/README.md) | the CLI's internals (`lolloctl` itself is at the root), and the CLI-wide rules |
  | [compose/](compose/README.md) | the overlays and their merge order, and the host's shared Gotenberg |
  | [vault/](vault/README.md) | the vault |
  | [gmail-triggers/](gmail-triggers/README.md) | Gmail triggers |
  | [news-radar/](news-radar/README.md) | news-radar |
  | [code-server/](code-server/README.md) | the code editor: the gate, the editor's image and the shell's image |
  | [outlook/](outlook/README.md) | the Outlook sidecar |
  | [browser/](browser/README.md) | the agents' browser: the engine (Chromium and its display) and `lollo-browser`, which drives it |
  | [notifications/](notifications/README.md) | the lollo's notifications: the one sender of Web Push for the vault, the browser, Gmail triggers and News Radar, and the page that turns them on |
  | [landing/](landing/README.md) | the lollo's landing page, and [landing/executor/](landing/executor/README.md), the executor that runs in the app-server |
  | [lollo-common/](lollo-common/README.md) | the sign-in and request checks, styles and icons the lollo services share |
  | [pipelock/](pipelock/README.md) | the egress proxy's image and policy |
  | [doc-tools/](doc-tools/README.md) | the document tools' image and the PDF MCP server |
  | [agent-skills/](agent-skills/README.md) | the skills installed into every agent |
  | [backup/](backup/README.md) | the image `lolloctl backup` copies with |
  | [release/](release/README.md) | releases: the published images, their content tags, the lolloctl image and its wrapper |
  | [tests/](tests/README.md) | the CLI's offline tests: the stubs and helpers |

- **Design records**, kept as written, with a note where the build later differed: [code-server/DESIGN.md](code-server/DESIGN.md), [gmail-triggers/DESIGN.md](gmail-triggers/DESIGN.md), [landing/DESIGN.md](landing/DESIGN.md) (the lollo host and the lollo-wide executor), [lib/DESIGN.md](lib/DESIGN.md) (installing without a clone), [news-radar/DESIGN.md](news-radar/DESIGN.md), [outlook/DESIGN.md](outlook/DESIGN.md).
- **The user and admin guides** in [docs/](docs/): each feature's security model (what it guarantees and what it does not) is there; the folder README says how it is enforced.

## Building and testing
The CLI has no build step. From a clone, `lolloctl up` builds the sidecar images; a release pulls them. The commands (the same block as in AGENTS.md):
```bash
tests/run.sh                 # all offline tests (docker, curl, dig, gh, secret-tool are stubbed)
tests/run.sh <pattern>       # only tests whose function name contains <pattern>, e.g. tests/run.sh test_add_
shellcheck -x lolloctl lib/*.sh scripts/*.sh pipelock/entrypoint.sh tests/run.sh tests/run-sidecar.sh tests/run-pipelock.sh tests/run-browser-acceptance.sh tests/stubs/* doc-tools/bin/* doc-tools/lib/launch.sh code-server/editor/bin/* code-server/editor/entrypoint.sh code-server/editor/tests/test.sh release/content-tag release/dev-tag release/lolloctl-wrapper.sh
tests/run-sidecar.sh vault            # vault tests (pytest in its image's `test` stage; needs Docker)
tests/run-sidecar.sh vault -k vault   # extra args go to pytest
tests/run-sidecar.sh gmail-triggers    # Gmail triggers' tests (pytest; the executor's run with landing)
tests/run-sidecar.sh news-radar         # News Radar's tests (pytest: schedules, fetcher, extractors, reports, page)
tests/run-sidecar.sh code-server       # the code editor's gate (pytest), plus the editor image's tests when no args are given
node --test 'landing/executor/tests/*.test.mjs'         # lollo executor tests on the host
tests/run-pipelock.sh                  # the pipelock image and config against a real pipelock (needs Docker, not the internet)
tests/run-browser-acceptance.sh        # both browser images, pipelock and hostile pages on internal networks: stack, loopback and rebinding unreachable, no UDP, secrets masked, site check, task isolation, engine refused, receipts (needs Docker)
node --test tests/mcp-servers.test.mjs # lib/mcp-servers.mjs against temp settings files
node --test tests/check-doc-links.test.mjs # the link checker against temp Markdown trees
node scripts/check-doc-links.mjs       # every relative link and anchor resolves; every folder README has its agents' pointer
npx --yes --package "renovate@$(sed -n 's/^ *RENOVATE_VERSION: //p' .github/workflows/renovate.yml)" renovate-config-validator --strict  # .github/renovate.json5 (Node 24)
tests/run-sidecar.sh landing            # the landing page and its executor API (pytest), plus the lollo executor's tests (node --test in `tests/run-sidecar.sh`'s `NODE_IMAGE`) when no args are given
tests/run-sidecar.sh doc-tools         # the PDF MCP's tests (pytest in the doc-tools image's `test` stage, Debian 12 like the app-server), plus the OfficeAgent download's hash check when no args are given
tests/run-sidecar.sh outlook           # the Outlook sidecar's tests (pytest: levels, recipients, tokens, client, enforcement)
tests/run-sidecar.sh browser           # the browser's service (pytest in its image's `test` stage), plus the engine's own cases (browser/engine/tests/run.sh: sandbox, policies, refusals; needs Docker on Linux with unprivileged user namespaces) when no args are given
tests/run-sidecar.sh notifications   # the notifications service (pytest in its image's `test` stage), plus its service worker's tests (node --test in `tests/run-sidecar.sh`'s `NODE_IMAGE`) when no args are given
```
- **Before changing a folder, run every command in its README's "Build and test"**. Those sections are the one list of what covers what; they also name the suites another folder shares, such as the executor's and Gmail triggers' two ends of one protocol.
- **`tests/run-sidecar.sh <dir>` takes a folder with a Dockerfile:** `vault`, `gmail-triggers`, `news-radar`, `code-server`, `outlook`, `landing`, `doc-tools`, `browser` or `notifications`. `lollo-common/` has no image or tests of its own; before changing it, run the eight suites that use it (its [Build and test](lollo-common/README.md#build-and-test)).
- **Before changing docs:** `node scripts/check-doc-links.mjs`.
- **End to end**, against real images (Docker, and the internet for the first build; throwaway containers only): `scripts/doc-tools-e2e.sh`, and `scripts/code-server-e2e.sh --browser` before keeping a new code editor extension or setting.

CI (`.github/workflows/ci.yml`) runs all of these but the end-to-end scripts on every branch push, by hand from Actions ("Run workflow"), and before every release or dev build (`publish.yml` calls it, on the commit it publishes). A new test script or linted file goes there too, and in both copies of the block above. A new job also goes in the `needs` of `ci-passed`, the job that passes only when every other one did: it is the one check the `Main branch` ruleset requires, so a job missing from it would not hold back a merge. `test_ci_gate_needs_every_job` (`scripts/check-ci-gate.sh`) fails when one is missing.

## Dependency updates
Renovate keeps the pinned versions current. It runs from `.github/workflows/renovate.yml` as a GitHub App, reads `.github/renovate.json5`, and opens a PR per update (one per package across the `pyproject.toml` files). CI runs on each, as on any branch.

- **What it updates.** The Actions in `.github/workflows/`; the base images of every Dockerfile and the Gotenberg image in `compose/shared/gotenberg.yml`; the packages of each `pyproject.toml`; and, through its own regex rules, the pins no built-in manager reads: `config.env.example`'s `LETTUCE_REF`, `SHELLCHECK_VERSION`, `PIPELOCK_VERSION`, `CODE_SERVER_VERSION`, `OFFICEAGENT_VERSION`, doc-tools' `PYTHON_VERSION`, the images and pip pins of the test and end-to-end scripts, and Renovate's own version. A new pin uses one of those forms, or gets its own rule in `renovate.json5`.
- **When.** Tuesdays and Fridays at 16:17 UTC, Saturdays and Sundays at 07:17 UTC: `renovate.yml`'s cron, the only schedule. GitHub may start a run hours late or skip one, so `renovate.json5` has no `schedule` of its own: with one, a late run would create and update nothing. "Run workflow" runs it now.
- **What merges on its own.** Patch, minor and digest updates three days after their release, once CI passes: Renovate turns on GitHub's auto-merge, and the `Main branch` ruleset requires CI's `ci-passed` job, which passes only when every other CI job passed. Never a major update, and not these, whose PRs name what to do first:
  - Any Lettuce update, patch tags included. Lettuce defines the isolation every stack relies on, so a person reads upstream's Compose changes and walks [the checklist above](#upgrading-lettuce_ref) before merging. Its PRs are still held one day after the tag, and its patch and minor updates come in separate PRs.
  - code-server and Gotenberg minor updates. Their upgrades have steps CI does not run ([code-server's](code-server/README.md#maintaining), [Gotenberg's](doc-tools/README.md#maintaining)), so only their patch updates merge on their own.
  - A new Python minor, which changes every sidecar's interpreter.
  - Playwright (the pip package and the browser image, in one PR): only `scripts/code-server-e2e.sh --browser` checks that they match, and CI does not run it.
  - doc-tools' Python and uv, in one PR (a Python patch with a uv patch, a minor with a minor): uv downloads that Python and knows only the releases out before it. A Python patch alone still merges on its own when CI passes; when it needs a uv minor, its build fails and it waits for that uv PR.
  - An update whose registry gives no release date (ghcr.io and mcr.microsoft.com give none, Docker Hub none when its tag API fails), since it cannot be held.

  A PR whose CI fails stays open.
- **What goes with a version.** `scripts/renovate-post-upgrade.sh KIND` recomputes it in the same branch: the SHA-256 of shellcheck's, code-server's and OfficeAgent's downloads (OfficeAgent's checked against its `SHA256SUMS` and its build attestation), the commit of Pipelock's tag, and `doc-tools/requirements.lock`, compiled again when doc-tools' packages, Python or uv change, which also brings its indirect dependencies up to date. It refuses a version that is not a plain number and writes nothing when a lookup fails. Renovate then still opens the PR, with auto-merge on and a warning, so CI has to catch what was left stale: shellcheck's hash fails the `shellcheck` job, code-server's the editor build and OfficeAgent's the `office` stage (both in `tests/run-sidecar.sh`), Pipelock's commit `tests/run-pipelock.sh`'s build, a lock without the new pins `test_doc_tools_lock_has_every_pin_its_pyproject_names`, and one whose header names another Python minor or uv than the Dockerfile pins `test_doc_tools_lock_is_compiled_for_the_pinned_python_and_uv`. Run it too when moving one of those pins by hand. `renovate.yml` lets Renovate run that script only, and gives it the workflow's read-only token; the app's token stays with Renovate.
- **What a merge costs at the next release.** A changed Dockerfile, `pyproject.toml` or lock changes that image's content tag ([release/README.md](release/README.md#images-are-named-by-their-content-never-by-the-release)), so the release restarts that sidecar, and an update to the vault's locks the vault.
- **One-time setup**, by a repository admin:
  1. A GitHub App with no webhook, with read and write on Contents, Pull requests, Issues (Renovate's dashboard issue), Workflows, Commit statuses (Renovate's own checks; without it a run stops after its first branch) and Checks, and read on Metadata, installed on this repository only.
  2. Its Client ID (on the App's settings page, under "About") as the repository variable `RENOVATE_CLIENT_ID`, and its private key as the secret `RENOVATE_APP_PRIVATE_KEY`.
  3. "Allow auto-merge" on in the repository's settings.
  4. The `Main branch` ruleset requiring the status check `ci-passed` (from GitHub Actions) and nothing else, with repository admins allowed to bypass it so pushes to `main` still work. That job waits for every other CI job and fails unless all passed, so a new job needs no ruleset change. Without the required check, GitHub's auto-merge would merge before CI ends; with a list of jobs instead, it would merge past any job left off the list.
  5. The other settings that guard a release: the `Release tags` and `Hotfix branches` rulesets, and immutable releases ([release/README.md](release/README.md#the-repositorys-settings-guard-every-release)). All of them are recorded in `release/github-settings.json`; `scripts/check-github-settings.sh` names any difference with the live ones. Run it after changing a setting.

## Writing docs
Each audience has its own place:

| Audience | Where | What goes there |
|---|---|---|
| Someone arriving with no context | [README.md](README.md) | what lollo-rozzo offers, requirements, quickstart, and the index of every doc |
| People who use a stack | [docs/user-guide.md](docs/user-guide.md), and each guide's "Using it" section | what they see and do, in the product's own words |
| Admins who install and run it | the rest of [docs/](docs/) | `lolloctl` commands, data and backups, troubleshooting, and each feature's security model: what it protects and what it does not |
| Developers | this page, [ARCHITECTURE.md](ARCHITECTURE.md), the folder READMEs, the design records | wiring, function and file names, the rules and how each is enforced, tests, maintenance (pin bumps, upgrades of bundled tools) |
| Coding agents | [AGENTS.md](AGENTS.md) (`CLAUDE.md` links to it), and each folder's `AGENTS.md` pointer | one-line directives and the commands, each directive linking to its rule in the developer docs |

The rule of thumb: running `lolloctl`, using a page or knowing what is protected belongs in `docs/`; editing tracked files, how something is wired, the rules and tests belong with the developers. Each fact has one home, and the other places link to it.

- **A rule lives in the developer docs.** Changing one edits its folder README or this page, then the AGENTS.md directive if its one-line form changed. AGENTS.md never carries a rule's detail.
- **Never claim more than is true.** When a security model is written in plain language, every limit stays in the user doc: pipelock is advisory (a boundary only for the browser's engine, its only way out), the vault's placeholder delivery is not a boundary, agents are root in their stack, and a folder in the code editor must never be trusted. Only the mechanism moves to the folder README.
- **Keep the guides' file names and `docs/cloudflare-setup.md`'s step numbers.** `lolloctl`'s messages cite them (`docs/cloudflare-setup.md, step 5`, `docs/vault.md`, `docs/doc-tools.md`, `docs/google-setup.md`), and `tests/run.sh` asserts some of those messages.
- **Don't add files to `doc-tools/` or `lollo-common/` for docs.** `doc_tools_tag` (`lib/common.sh`) hashes everything in `doc-tools/` but `tests/`, `README.md`, `AGENTS.md`, `CLAUDE.md` and Python caches, and `lollo-common/.dockerignore` leaves out only `README.md`, `AGENTS.md` and `CLAUDE.md`: any other file there rebuilds an image, and for `doc-tools/` refills the tools' volume and recreates every app-server.
- **Each folder README has an agents' pointer next to it:** an `AGENTS.md` that tells a coding agent to read the README's "Rules" and run its "Build and test" before changing the folder, and a `CLAUDE.md` symlink to it, which Claude Code loads when it works in that folder. The pointer holds no rule; a new folder README gets one too. `node scripts/check-doc-links.mjs` checks that every README has it.
- **Diagrams** are archify candidates in `docs/diagrams/`: `<name>.json` is the source, finalised to `<name>.html` (interactive) and exported to `<name>.svg` with the viewer's own SVG export; the docs embed the SVG. User-level diagrams (`lollo-rozzo-at-a-glance` and one `*-flow` per extra) are embedded from README and `docs/`. The developer wiring diagrams are embedded from ARCHITECTURE.md and the folder READMEs, with one exception: `lollo-rozzo-overview`, one stack with every lollo profile on, is also embedded from docs/architecture.md, since admins operate those containers.
- **When the wiring changes**, update that folder's README and regenerate its diagram; a change to containers, networks, volumes or routes also updates ARCHITECTURE.md, [docs/architecture.md](docs/architecture.md) and the `lollo-rozzo-overview` diagram. A change to `landing/executor/run.mjs`, `LOLLO_INSTALL`, `executor_cron` or an `/executor/v1/` route updates [landing/executor/README.md](landing/executor/README.md). A change in what a person or admin sees or does updates the guide and its flow diagram.

## Sensitive data
This repo is public, and every operator runs it against their own Cloudflare account, domain and users. Nothing tracked may identify a real deployment.
- **Never commit secrets:** API tokens, tunnel tokens, `SESSION_SECRET`, VAPID private keys, passwords, or any value copied out of `config.env`, `stack.env` or `.secrets/`. That includes test fixtures, docs, commit messages and PR descriptions.
- **Never commit personal or deployment-specific values:** real email addresses, names, domains or hostnames, Cloudflare account, zone, app, tunnel or record ids, IP addresses, or local paths such as `/home/<user>/...`.
- **Use the placeholders:** stack names `alfred` and `hal`, agent name `lucius`, emails like `alfred@gmail.com` or `hal@example.com`, domains under `example.com` or `example.org`, and the stub ids (`acc1`, `zone1`, `tun1`, ...).
- **Redact first** when pasting command output, logs or rendered Compose config into docs, tests or issues.
- **Review the staged diff for these values before committing.** When a new kind of instance file appears, add it to `.gitignore` rather than committing it. The untracked instance data today: `config.env`, `.secrets/cloudflare-api-token`, `upstream/`, `stacks/<name>/stack.env` and `stacks/<name>/state/`.
