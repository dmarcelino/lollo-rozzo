# Agents Guidance

This file provides guidance to agents when working with code in this repository. It is the short version: directives and commands. The rules themselves, with their reasons and how each is enforced, live in the developer docs; every directive links to its rule.

## What this is
Lollo Rozzo is an opinionated, batteries-included way to run [Lettuce](https://github.com/dmarchevsky/lettuce) for several people on one host: one isolated stack per person behind Cloudflare Access, plus extras such as a secrets vault, Gmail triggers, News Radar, a code editor, an egress proxy, MCP servers and agent skills. `lolloctl`, a Bash CLI, runs the single-user stacks, one per person. Each stack is its own Docker Compose project behind its own Cloudflare Tunnel and two Cloudflare Access applications (Google login), one for Lettuce and one for the lollo pages. There is no multi-user code: isolation comes from separate stacks, authentication from Cloudflare.

## Read before you change
- **Before editing a folder, read its README's "Rules" section, and before you finish run every command in its "Build and test".** Each folder with a README has an `AGENTS.md` pointer to it (Claude Code loads its `CLAUDE.md` symlink when it works there). Before a cross-cutting change (an upstream seam, `check_stack`, a new profile or lollo sidecar, a Lettuce upgrade), read the matching section of [CONTRIBUTING.md](CONTRIBUTING.md).
- **When a directive here and a developer doc disagree, the developer doc wins**; fix this file.
- [ARCHITECTURE.md](ARCHITECTURE.md) maps the whole stack and the repo.

The "Build and test" sections are the one list of checks; this table only links to them.

| Folder | Rules | Checks |
|---|---|---|
| `lolloctl`, `lib/`, `scripts/` | [lib/README.md](lib/README.md#rules), [CONTRIBUTING.md](CONTRIBUTING.md#what-check_stack-enforces) | [lib](lib/README.md#build-and-test) |
| `compose/` | [compose/README.md](compose/README.md#rules) | [compose](compose/README.md#build-and-test) |
| `vault/` | [vault/README.md](vault/README.md#rules) | [vault](vault/README.md#build-and-test) |
| `gmail-triggers/` | [gmail-triggers/README.md](gmail-triggers/README.md#rules) | [gmail-triggers](gmail-triggers/README.md#build-and-test) |
| `news-radar/` | [news-radar/README.md](news-radar/README.md#rules) | [news-radar](news-radar/README.md#build-and-test) |
| `code-server/` | [code-server/README.md](code-server/README.md#rules) | [code-server](code-server/README.md#build-and-test) |
| `landing/` | [landing/README.md](landing/README.md#rules) | [landing](landing/README.md#build-and-test) |
| `browser/`, `compose/browser.yml` | [browser/README.md](browser/README.md#rules), [compose/README.md](compose/README.md#the-browsers-engine-has-one-way-out) | [browser](browser/README.md#build-and-test) |
| `notifications/`, `compose/notifications.yml` | [notifications/README.md](notifications/README.md#rules) | [notifications](notifications/README.md#build-and-test) |
| `mail-screen/`, `compose/mail-screen.yml` | [mail-screen/README.md](mail-screen/README.md#rules) | [mail-screen](mail-screen/README.md#build-and-test) |
| `landing/executor/` | [install](landing/executor/README.md#install), [trust](landing/executor/README.md#trust) | [executor](landing/executor/README.md#build-and-test) |
| `lollo-common/` | [lollo-common/README.md](lollo-common/README.md#rules) | [lollo-common](lollo-common/README.md#build-and-test) (the eight suites that use it) |
| `pipelock/` | [pipelock/README.md](pipelock/README.md#rules) | [pipelock](pipelock/README.md#build-and-test) |
| `doc-tools/` | [doc-tools/README.md](doc-tools/README.md#rules) | [doc-tools](doc-tools/README.md#build-and-test) |
| `agent-skills/` | [agent-skills/README.md](agent-skills/README.md#rules) | [agent-skills](agent-skills/README.md#build-and-test) |
| `backup/` | [backup/README.md](backup/README.md#rules) | [backup](backup/README.md#build-and-test) |
| `release/`, `VERSION`, `REBUILD`, `.github/workflows/publish.yml`, `.agents/skills/release/` | [release/README.md](release/README.md#rules) | [release](release/README.md#build-and-test) |
| `tests/` | [tests/README.md](tests/README.md) (the stubs and helpers) | [tests](tests/README.md#build-and-test) |
| `.github/renovate.json5`, `.github/workflows/renovate.yml`, `scripts/renovate-post-upgrade.sh` | [CONTRIBUTING.md](CONTRIBUTING.md#dependency-updates) | `tests/run.sh test_post_upgrade_`, and `renovate-config-validator --strict` (Commands) |
| `docs/`, any `*.md` | [CONTRIBUTING.md](CONTRIBUTING.md#writing-docs) | `node scripts/check-doc-links.mjs` |

## Directives

### Upstream ([CONTRIBUTING.md](CONTRIBUTING.md#relationship-to-upstream))
- Never modify Lettuce without an explicit request: neither the `upstream/` clone nor the upstream repository (code, issues, PRs). Say when a change would fit better upstream, and stop there.
- Plug in only through the supported seams. A new dependency on a Lettuce internal is redesigned away, or adds a row to the upstream seams named today in [CONTRIBUTING.md](CONTRIBUTING.md#upstream-seams).
- Overlays restrict, never redefine: never replace an upstream service's image, entrypoint, command or internal env. The written exceptions are `networks.yml` (the internal `agents` and `lettuce-ingress` networks on upstream services), `pipelock-proxy.yml` (with `lollo-pipelock`: the app-server's networks replaced by those two, proxy variables on five upstream services, an SSH drop-in in the app-server and the BFF), `doc-tools.yml` (a mount and a network on the app-server) and `healthchecks.yml` (when upstream's two health checks run, never what they run); leave them be. A new one needs a written reason in [compose/README.md](compose/README.md#rules) first, then a mention here.
- No second way into an agent: no command or sidecar opens a connection to the app-server or starts a turn; `compose exec` for files and read-only CLI calls is the limit. Gmail triggers and News Radar, through the lollo executor and letta-code's scheduler, are the only exceptions. Another sidecar starting turns, or a new way around the BFF, needs a written reason in CONTRIBUTING first, and goes under `/<sidecar>/` on the lollo host, never on Lettuce's.
- Don't write into what Lettuce manages (settings, MCP list, memory, workspaces). Where we must write, we own a namespace: `skills` its manifest, the executor install its own files; the one write into the MCP list is `mcp`, with its four kinds of entries. Never turn an upstream feature on by editing its files.
- Keep upstream's defences on: strictest auth settings, no disabled boot check, nothing secret under `stacks/<name>/state/`, never shorten the BFF's `stop_grace_period`.
- Name new profiles `lollo-<name>`. Move `LETTUCE_REF` only with `lolloctl upgrade <tag>`, and walk [the upgrade checklist](CONTRIBUTING.md#upgrading-lettuce_ref); Renovate never merges a Lettuce update on its own; a person walks the checklist ([Dependency updates](CONTRIBUTING.md#dependency-updates)).

### The CLI ([lib/README.md](lib/README.md#rules))
- Never source `config.env` or `stack.env`; use `env_get`, `env_set`, `env_unset` and `cfg`. No quotes or inline comments in them. `stacks.conf` too: `conf_entries`, `conf_set`, `conf_unset`.
- Instance paths go through `LOLLO_DATA` (`config_file`, `stack_dir`, `upstream_dir`...), code paths through `LOLLO_HOME`; never mix them ([rule](lib/README.md#code-and-data-are-apart)).
- `apply` never removes a stack; it sets each stack's profile list from `stacks.conf` (its own column, else `config.env`'s `PROFILES`) and never writes `config.env`; `add`, `users`, `remove` and `profiles <name>` keep `stacks.conf` in step ([rule](lib/README.md#stacksconf-is-kept-in-step-and-apply-never-removes)).
- `up` never builds a published image in release mode, and the shell's base is the app-server's image by name, never `service:app-server` ([rule](lib/README.md#up-builds-only-what-is-built-on-this-host)).
- In release mode every host path lolloctl hands Docker is mounted at the same path in its container; a new one goes in the wrapper and through `require_mounted` ([rule](lib/README.md#every-host-path-is-the-same-inside-lolloctls-container)).
- Every Compose call goes through `compose NAME ...` (or `compose_env`, `compose_shared`); plain `docker` through `host_docker`.
- Keep `add`'s creation order and `remove`'s reverse order, storing each id as soon as it exists and unsetting it only on success; tests assert the exact order. `up` makes no Cloudflare call.
- Never put the Cloudflare API token, or any token, in argv: tokens go on stdin or as `-e NAME`.
- `users` changes the Access policy and `ALLOWED_USERS` together. `cf_app_body` is the one definition of both Access applications' settings.
- A stack runs its own list (`stacks.conf`'s third column) or the default (`config.env`'s `PROFILES`), resolved only by `stack_profiles`; every list holds `REQUIRED_PROFILES` (`require_minimum`). Lists change through `lolloctl profiles` (the default, or one stack's), `add --profiles`, or an edit of `stacks.conf` or `config.env` followed by `apply`; never tell operators to edit a `stack.env` list by hand. Shared host pieces (Gotenberg) run while any stack has their profile ([rule](lib/README.md#each-stack-runs-its-own-list-or-the-default)).
- Never pass `COMPOSE_PROFILES` or `LOLLO_PROFILES` to a sidecar other than `landing`: a profile change would recreate it, and recreating the vault locks it.
- Never rotate the VAPID keys, the BFF's (`PUSH_VAPID_*`) or the lollo's (`LOLLO_VAPID_*`, the notifications service's): every push subscription would break. The vault's and the browser's own pairs (`VAULT_VAPID_*`, `BROWSER_VAPID_*`) were retired once, when the notifications service took over; that was not a rotation, nothing makes or reads them again, and they stay in `stack.env` until a later release removes them.
- Use `lolloctl restart`, never a single-service restart; the BFF alone (`refresh_mcp_skill`) is the one exception.
- `toolbox` is a `docker run`, never a `compose exec`, and keeps the operator's credentials out of the stack. Each credential (`gh`, `ssh`, `claude`) is opt-in, by flag or `use` line, in lolloctl and the wrapper alike; it mounts the fixed `state/workspaces`, never a path built from an agent id, and uses an id only once it matches `AGENT_ID_RE`; it scans the workspace first, without credentials or network, and forces git's settings ([rule](lib/README.md#toolbox-keeps-the-operators-credentials-out-of-the-stack)).
- `audit` reads a stack's state only from a backup-image container (read-only, no network) and the container's changes from `docker diff`, never through `compose exec`; it only reports and never stops `status`, `up`, `skills` or `backup`; acceptances stay in `stacks/<name>/audit-accepted`, outside `state/`. Backups choose what they leave out from the code, never from the agent-writable manifest ([rule](lib/README.md#the-runtime-audit-reads-the-state-from-outside-the-agents-reach-and-only-reports)).
- Text read from a container goes through `printable` (or `inert_stderr` for a non-interactive `compose exec` into the app-server) before lolloctl prints it ([rule](lib/README.md#text-from-containers-is-printed-inert)).
- lolloctl owns the data directory's `AGENTS.md` (and its `CLAUDE.md` symlink), the guide for an operator's own agent: written from `lib/operator-agents.md` by `init` and `_after-upgrade` only, a file lolloctl did not write kept with a warning, `AGENTS.local.md` never touched. It stays on the lolloctl surface and is advice, not a boundary; a new command goes into its tier table ([rule](lib/README.md#lolloctl-owns-the-data-directorys-agents-guide)).
- A new safety rule goes into `check_stack`, with a `test_check_*` test, and into [CONTRIBUTING.md](CONTRIBUTING.md#adding-a-rule) or its folder's "Rules". Remember that a container Docker restarts on its own is not re-checked.

### Features
- **Vault** ([rules](vault/README.md#rules)): never add an MCP tool that edits secrets or bypasses approval; never write vault data, keys or the passphrase unencrypted or to logs; never mount `vault-data` elsewhere (only `backup`, read-only, and `restore`); agent activity must not extend the auto-lock; an erase without the passphrase always waits its delay and tells every device, and is scheduled only once `lollo-notifications` has accepted its notice.
- **Code editor** ([rules](code-server/README.md#rules)): nothing an agent wrote may run in the editor's container. Never add an extension, setting or flag that runs code, trusts a workspace or opens a port.
- **Lollo pages** ([lollo-common rules](lollo-common/README.md#rules), [landing rules](landing/README.md#rules)): every page checks Fetch Metadata (`check_fetch`) and sets COOP; every page keeps its body between Cloudflare's `email_off` comments, and rendered text stays autoescaped ([rule](lollo-common/README.md#addresses-reach-the-page-as-written)); the landing page has no script; every lollo service accepts only `CF_LOLLO_AUD` and `LOLLO_ORIGIN`.
- **Executor** ([install](landing/executor/README.md#install), [trust](landing/executor/README.md#trust)): only `sync_executor` installs or removes it (from `up`, `add` and `profiles`), through `compose exec`, replacing only its own files; its token is never rotated automatically. The executor runs `letta` from an argument array, never a shell. It and the sidecars share no directory and treat each other's data as untrusted.
- **Gmail triggers** ([rules](gmail-triggers/README.md#rules)): with screening on (the person's switch, off by default) it reads a message's body only to send it to `lollo-mail-screen`, never stores, logs, shows or forwards it; a trusted sender is an exact `ALLOWED_USERS` or page-list address that passed Gmail's DMARC check, never a rule's sender list; only an untrusted sender's mail at `high`, with the Spam move on and a write scope, goes to Spam, and every quarantine stays listed for release; screening never stops mail: any failure lets it run unscreened; notices give counts and a link, never a sender, subject or body; `SCREEN_TOKEN` is held only by this service and the screen.
- **News Radar** ([rules](news-radar/README.md#rules)): a monitor starts a turn only once the person confirmed it, at its schedule, when something is new, within the daily cap, and reads only sites the person confirmed; a report carries a broken source's reason code, never the site's text; the service never creates `letta cron` tasks; specs are data, never code, and no page script runs; the fetcher reaches public addresses only and honours robots.txt (a feed's own URL excepted); no model in the service.
- **Browser** ([rules](browser/README.md#rules)): Chromium's sandbox is always on (never `--no-sandbox`, a capability or another seccomp profile, and `up` never falls back without it); the engine's only way out is its own pipelock, `lollo-browser-pipelock` (no other network for it, no other member on `browser`, never `PIPELOCK_ALLOW_PRIVATE`), and it never reaches any stack's Lettuce or lollo host or the Access team domain (`LOLLO_DENY_HOSTS`, lolloctl's, refused by that pipelock and Chromium's policy, never kept in a sign-in); no tool that evaluates script, opens developer tools or touches files; secret values are never in a tool result, screenshot or log; per-site settings and kept sign-ins change only on the person's page, never through MCP; `browser-data` is never backed up.
- **Notifications** ([rules](notifications/README.md#rules)): a sender (the vault, the browser, Gmail triggers, News Radar) notifies only through `lollo-notifications`, with a token of its own held only by it and that service, never by the app-server; a sender says only what is its own (a link under `/<source>/`, a tag starting `<source>-`); no title or body in logs; no notification actions, a tap only opens a page; the vault's erase is scheduled only once the service accepted its notice.
- **Mail screen** ([rules](mail-screen/README.md#rules)): it is detection, never a boundary: describe it so (mail written to pass its checks passes) and never relax another control because of a verdict; a verdict, a log line or anything it stores carries levels and codes, never text from the email; each caller (`SCREEN_SOURCES`) has a token of its own held only by it and `lollo-mail-screen`, never by the app-server; the model key is only in `.secrets/mail-screen-api-key` and the service's environment (never `config.env`, `stack.env` or argv); the judge gets no tools and its answer is held to a level and codes; a failure or a missing model never stops mail, which goes through unscreened; every email it screens goes to the operator's model, directly, never through pipelock, and the docs say so; it has no page, route or volume.
- **Pipelock** ([rules](pipelock/README.md#rules)): with `lollo-pipelock` it is the only way out of the app-server's network namespace (internal networks only; `lolloctl check` holds it), but it checks hosts only: describe it as recording where data goes, never as stopping data to a public site. The browser's engine has its own instance (`PIPELOCK_ROLE=browser`), which never gets private destinations; only the agents' gets them, from `PIPELOCK_DIRECT` through lolloctl. A service agents or the executor call inside the stack goes in `NO_PROXY` and on `agents`. `telegram`, `slack` and `whatsapp` stay refused beside `lollo-pipelock` while letta-code's channel clients ignore the proxy.
- **Doc-tools** ([rules](doc-tools/README.md#rules)): lolloctl owns the image, volume and networks; Compose only uses them. Only the app-server mounts the tools.
- **Skills** ([rules](agent-skills/README.md#rules)): only `skills` installs them, replacing only its own; names never match upstream's; text stays generic.
- **Backup and restore** ([rules](backup/README.md#rules)): they touch the state only through their own container, never into this repo; Lettuce's Google volumes only with `--with-google`, the Cloudflare API token never; `restore` refuses a running stack.
- **Releases** ([rules](release/README.md#rules)): images are named by content, never by release; `doc-tools` and `code-server/exec` are never published; no `latest`; a file lolloctl reads at run time goes into the `lolloctl` image. Release tags go only on `main` or a `hotfix/*` branch, and the repository's rulesets and immutable releases match `release/github-settings.json` (`scripts/check-github-settings.sh`); a pull request's dev build is only a `lolloctl:vX.Y.Z-dev.<slug>.<N>` tag (no git tag, no GitHub release), and its job never writes to the repository. Cut a release with the `release` skill (`.agents/skills/release/`): its highlights go in `release/NOTES.md`, never `[ci skip]` on a commit that gets tagged.

### Docs ([CONTRIBUTING.md](CONTRIBUTING.md#writing-docs))
- README introduces and indexes, `docs/` is for users and admins, and CONTRIBUTING, ARCHITECTURE and the folder READMEs are for developers. This file holds directives only.
- A rule change edits its developer doc, then the directive here if its one-line form changed.
- Never claim more than is true: pipelock is the agents' only way out but checks hosts only (it records, it does not stop data to a public site), the vault's placeholders not a boundary, never trust a folder in the code editor.
- Keep the guides' file names and `docs/cloudflare-setup.md`'s step numbers: `lolloctl` messages cite them and tests assert some.
- Never add a file other than `README.md`, `AGENTS.md` and `CLAUDE.md` to `doc-tools/` or `lollo-common/` for docs: it would rebuild images.
- A new folder README gets an `AGENTS.md` pointer and a `CLAUDE.md` symlink to it; `node scripts/check-doc-links.mjs` fails without them.
- A wiring change updates the folder README and its diagram; a container, network, volume or route change also updates ARCHITECTURE.md, docs/architecture.md and `lollo-rozzo-overview`; a change to what people or admins see updates the guide and its flow diagram.

### Sensitive data ([CONTRIBUTING.md](CONTRIBUTING.md#sensitive-data))
- Never commit secrets or values from `config.env`, `stack.env` or `.secrets/`, nor real emails, names, domains, Cloudflare ids, IPs or `/home/<user>` paths: not in code, tests, docs, commits or PR descriptions.
- Use the placeholders: `alfred`, `hal`, `lucius`, `lollito` (a local test stack), `alfred@gmail.com`, `hal@example.com`, `example.com`, the stub ids. Redact pasted output.
- Review the staged diff before committing; add new instance files to `.gitignore`.

## Commands
```bash
tests/run.sh                 # all offline tests (docker, curl, dig, gh, secret-tool are stubbed)
tests/run.sh <pattern>       # only tests whose function name contains <pattern>, e.g. tests/run.sh test_add_
shellcheck -x lolloctl lib/*.sh scripts/*.sh pipelock/entrypoint.sh tests/run.sh tests/run-sidecar.sh tests/run-pipelock.sh tests/run-browser-acceptance.sh tests/run-egress-acceptance.sh tests/stubs/* doc-tools/bin/* doc-tools/lib/launch.sh code-server/editor/bin/* code-server/editor/entrypoint.sh code-server/editor/tests/test.sh release/content-tag release/dev-tag release/lolloctl-wrapper.sh
tests/run-sidecar.sh vault            # vault tests (pytest in its image's `test` stage; needs Docker)
tests/run-sidecar.sh vault -k vault   # extra args go to pytest
tests/run-sidecar.sh gmail-triggers    # Gmail triggers' tests (pytest; the executor's run with landing)
tests/run-sidecar.sh news-radar         # News Radar's tests (pytest: schedules, fetcher, extractors, reports, page)
tests/run-sidecar.sh code-server       # the code editor's gate (pytest), plus the editor image's tests when no args are given
node --test 'landing/executor/tests/*.test.mjs'         # lollo executor tests on the host
tests/run-pipelock.sh                  # the pipelock image and config against a real pipelock (needs Docker, not the internet)
tests/run-egress-acceptance.sh         # the agents' way out with lollo-pipelock: pipelock, upstream's app-server and BFF images and witnesses on internal networks (no route or DNS around the proxy, SSH through it, LAN allow-list, the BFF's calls), and a real render of the overlays (needs Docker)
tests/run-browser-acceptance.sh        # both browser images, pipelock and hostile pages on internal networks: stack, loopback and rebinding unreachable, no UDP, secrets masked, site check, task isolation, engine refused, receipts (needs Docker)
node --test tests/mcp-servers.test.mjs # lib/mcp-servers.mjs against temp settings files
node --test tests/check-doc-links.test.mjs # the link checker against temp Markdown trees
node scripts/check-doc-links.mjs       # every relative link and anchor resolves; every folder README has its agents' pointer
npx --yes --package "renovate@$(sed -n 's/^ *RENOVATE_VERSION: //p' .github/workflows/renovate.yml)" renovate-config-validator --strict  # .github/renovate.json5 (Node 24)
tests/run-sidecar.sh landing            # the landing page and its executor API (pytest), plus the lollo executor's tests (node --test in `tests/run-sidecar.sh`'s `NODE_IMAGE`) when no args are given
tests/run-sidecar.sh doc-tools         # the PDF MCP's tests (pytest in the doc-tools image's `test` stage), plus the OfficeAgent download's hash check and its launcher working in an image without ICU when no args are given
tests/run-sidecar.sh browser           # the browser's service (pytest in its image's `test` stage), plus the engine's own cases (browser/engine/tests/run.sh: sandbox, policies, refusals; needs Docker on Linux with unprivileged user namespaces) when no args are given
tests/run-sidecar.sh notifications   # the notifications service (pytest in its image's `test` stage), plus its service worker's tests (node --test in `tests/run-sidecar.sh`'s `NODE_IMAGE`) when no args are given
tests/run-sidecar.sh mail-screen     # the mail screen (pytest in its image's `test` stage: extraction, fixed checks, the judge against a mock endpoint, levels, routes, logs)
```
The same block is in [CONTRIBUTING.md](CONTRIBUTING.md#building-and-testing); keep both and `.github/workflows/ci.yml` in step, and every CI job in `ci-passed`'s `needs` (the one check the `main` ruleset requires; `tests/run.sh test_ci_gate_` checks it). The CLI has no build step; from a clone `lolloctl up` builds the sidecar images, and a release pulls them. A clone's instance data is in its untracked `data/` (`config.env`, `stacks.conf`, `.secrets/`, `upstream/`, `stacks/`), never committed.

To try a change in a whole running stack, through the Lettuce UI and with a model answering, follow [tests/local-stack.md](tests/local-stack.md): on a Docker engine that runs no real stack, with the test stack named `lollito`.
