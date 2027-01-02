# tests

The CLI's offline tests and the scripts that run every other test suite. Each folder's own tests (the sidecars' pytest, the executor's `node --test`, the editor image's `test.sh`) are described in that folder's README. Which to run, and when: [CONTRIBUTING.md](../CONTRIBUTING.md#building-and-testing).

## Build and test
No build step. What a file here runs covers it: `tests/run.sh <pattern>` for the tests you changed or that use a changed stub (all of it for a change to how `run.sh` runs them), one folder's suite for `run-sidecar.sh` (CI runs every folder), `tests/run-pipelock.sh`, `tests/run-egress-acceptance.sh` and `tests/run-browser-acceptance.sh` for themselves, and `node --test tests/<name>.test.mjs` for a `*.test.mjs`. Shellcheck covers `run*.sh` and `stubs/*` ([CONTRIBUTING.md](../CONTRIBUTING.md#building-and-testing) has the line).

## Files
| File | What it does |
|---|---|
| `run.sh` | The CLI's tests, and `scripts/renovate-post-upgrade.sh`'s (`test_post_upgrade_*`): every `test_*` function, or those whose name contains the argument (`tests/run.sh test_add_`) |
| `stubs/` | `docker`, `curl`, `dig`, `gh`, `secret-tool`, `security`, `uname`, `colima` and `ssh` stand-ins that `run.sh` puts first on `PATH` |
| `run-sidecar.sh <dir>` | Builds a sidecar's image to its `test` stage and runs its tests in it; extra arguments go to pytest |
| `run-pipelock.sh` | The pipelock image and config against a real pipelock ([pipelock/README.md](../pipelock/README.md#build-and-test)) |
| `run-egress-acceptance.sh` | The agents' way out with `lollo-pipelock` against the real pipelock, app-server and BFF images, and a real render of the overlays ([pipelock/README.md](../pipelock/README.md#build-and-test)) |
| `run-browser-acceptance.sh` | The browser's acceptance suite (`browser/acceptance/`) against both real images and pipelock ([browser/README.md](../browser/README.md#build-and-test)) |
| `mcp-servers.test.mjs` | `lib/mcp-servers.mjs` against temp settings files, with hooks that land a concurrent write before and after its rename |
| `check-doc-links.test.mjs` | `scripts/check-doc-links.mjs` against temp Markdown trees |
| `local-stack.md` | How an agent builds a whole stack on one machine without Cloudflare, and tests a change through the Lettuce UI with a real model: [local-stack.md](local-stack.md) |

## How `run.sh` works
- Each test gets a copy of the repo in a temp dir: the code in `$H` (`$T/home`, `LOLLO_HOME`), its data in `$D` (`$H/data`, a clone's default `LOLLO_DATA`) and Lettuce's source at `config.env.example`'s tag in `$U` (`$D/upstream/$REF`). It runs under `set -e`, so a failing assert ends it.
- Tests run in parallel, `TEST_JOBS` at a time (default: one per CPU; `TEST_JOBS=1` runs them one by one). Each prints its block, failure details then `ok` or `FAIL`, when it ends, so the order varies; the failures are listed again at the end. A test therefore keeps everything it writes under its own `$T` and never relies on another test's files or on timing. `TMPDIR` points into the run's own folder, removed when it ends, so every temp dir (the tests' and lolloctl's) goes with it.
- `TEST_SHARD=<part>/<parts>` runs one part of the tests: every `<parts>`-th one of the list, after the pattern, so `TEST_SHARD=1/2` and `TEST_SHARD=2/2` together run each test once. CI's `cli` job runs the two side by side. A part that does not exist (`3/2`) or a malformed value exits 2 and runs nothing.
- `ctl` runs `lolloctl` with `LOLLO_DATA` set to `$CTL_DATA`, empty by default, so the tester's own environment never reaches it. `release_on` turns the copy into a released lolloctl: a `$H/RELEASE`, `CTL_DATA=$D`, and its container's mounts (`mounts PATH...`, in `$T/mounts.json`). `wrapper_in DIR` and `wctl DIR ARGS...` run the release wrapper from `DIR/bin`.
- `tests/stubs/{docker,curl,dig,gh,secret-tool,security,uname,colima,ssh}` come first on `PATH`. Nothing reaches the network, Docker or the real home.
- `lolloctl` runs docker under `env -i`, so the stubs read their settings from `$T/stub.env`, not the environment. Write one with `stub KEY=value`. Stub values can't hold spaces, since `stub.env` is sourced.

## The stubs

### curl (Cloudflare)
- Logs `curl METHOD PATH BODY` to `calls.log`, and the arguments to `argv.log`.
- Answers with canned ids: `acc1`, `zone1`, `pol1`, `app1`/`aud1`, `tun1`/`tuntok1`, `rec1`. The lollo's Access application is `app2`/`aud2` and its DNS record `rec2`. It also takes `PUT /accounts/acc1/access/apps/app1`, the application update.
- `STUB_CF_FAIL="METHOD /path"` forces a failure. `STUB_CF_TAKEN="host ..."` names that already exist in the zone (a DNS lookup finds them).
- `STUB_CF_ZONE_STATUS` and `STUB_CF_DNSSEC` set the zone's status (default `active`) and its DNSSEC (default `disabled`).
- Downloads from `github.com` (Lettuce's tag archive, a release's files) log `curl-get URL` and answer from `$T/github/<file name>`, failing when it is not there. `make_upstream_archive [TAG]` puts Lettuce's source there.
- Unknown routes fail, so a new Cloudflare call needs a route here.

### docker
- **Rendered config.** `compose config --format json` returns `$T/compose-config.json`, which tests overwrite to simulate rendered configs. It fills `${KEY}` from the `--env-file`, but `${LOLLO_DENY_HOSTS}` from its environment when lolloctl passes it (as Compose prefers the environment), and logs that file's `COMPOSE_PROFILES` as a `docker-env-file` line in `calls.log`. When set, it logs `DOC_TOOLS_NETWORK` and `DOC_TOOLS_VOLUME` as a `docker-env` line, and `PIPELOCK_DIRECT` and `LOLLO_DENY_HOSTS` as one each. Every `compose` call logs a `docker-env-images` line: `LOLLO_HOME`, `APP_SERVER_IMAGE`, `LETTA_IMAGE_NS` and, in release mode, `LOLLO_IMAGE_VAULT`.
- **Services.** `compose config --services` lists `app-server`, `bff` and the services of each profile in the `--env-file`'s `COMPOSE_PROFILES`, like upstream: `lollo-gmail-triggers`, `lollo-news-radar` and `lollo-pipelock` for their profiles, `lollo-code-server`, `lollo-code-server-editor` and `lollo-code-server-exec` for `lollo-code-server`, `lollo-outlook` for its profile, `lollo-browser-engine` and `lollo-browser` for `lollo-browser`, `landing` with any profile `compose/landing.yml` gives it, and `lollo-notifications` with any profile `compose/notifications.yml` gives it.
- **Containers.** `docker ps -a --filter label=com.docker.compose.project=...` answers from `$T/containers.txt` lines of `project service` (helper `containers NAME SERVICE...`). `compose ps --status running --services` counts every container of the project there as running, but one with a third word `paused` (helper `paused NAME SERVICE...`); `ps --status running --status paused --status restarting --services` counts them all.
- **Who holds Lettuce's port.** `exec -T bff sh -c` (`bff_listener`) prints `$T/bff-port-out` (helper `bff_port LISTENER SOCKET...`), else the BFF listening on 8080 with a socket of its own, and exits with `STUB_BFF_PORT_RC`; it touches none of the files below.
- **`exec`.** `letta agents list` inside `compose exec` answers from `$T/agents.json` (helper `agents NAME...`, ids `agent-1`, `agent-2`, ...) and swallows stdin like the real thing. Any other `exec`:
  - appends its stdin to `$T/exec-stdin.log`;
  - saves its `sh -c` script to `$T/exec-script` and the arguments after it, NUL-separated, to `$T/exec-args`. `run_exec_script ROOT [STDIN]` replays the script with `/root/.letta` and `/etc/cron.d` under ROOT; `exec_args` prints the arguments;
  - prints `$T/exec-stdout`, or `$T/exec-stdout-<group>` for a `lib/mcp-servers.mjs` run of that group when it exists, and writes `$T/exec-stderr` to its error output (so does `letta agents list`);
  - exits with `STUB_EXEC_RC`. `STUB_EXEC_FAIL_GROUP=<group>` makes that group's runs exit 3.
- **The runtime audit** (a `run` labelled `lolloctl.audit=`): saves its script (stdin) to `$T/audit-script` and runs it with the host's bash on the directory mounted at `/src` (the stack's real `letta-home` under `$D`, which the `test_audit_*` tests build: helpers `audited`, `lh`, `mcp_list`), or exits with `STUB_AUDIT_RC`. `compose ... ps -aq app-server` answers `app-server-cid` when `containers.txt` lists the stack's app-server, and `diff` prints `$T/diff-out` (or fails with `STUB_DIFF_RC`).
- **The toolbox's workspace scan** (a `run` labelled `lolloctl.toolbox-scan=`): saves its script (stdin) to `$T/scan-stdin`, prints `$T/scan-out` (findings, NUL-separated; helper `scan_finds FINDING...`) and exits with `STUB_SCAN_RC`.
- **`receipts`** (a `run` labelled `lolloctl.receipts=`), once a test made `$T/pipelock-data` (helper `pl_session C END_DAYS [START_DAYS]`): runs lolloctl's scripts for real, with the host's `sh` and that folder as `/data`. The n-th `verify-receipt` prints `$T/verify-<n>`, or the last one there is, and fails when it says `failed` (helper `verify_report N FAILED FINDING...`). `STUB_RECEIPTS_FAIL=<action>` makes that action of `RECEIPTS_CHANGE` fail before it does anything; `STUB_RECEIPTS_INT=<action>` lets it finish and sends lolloctl a Ctrl-C meanwhile. Without the folder it is any other `run`.
- **`run`.** Writes the value of each `-e NAME` to `$T/run-env.log`, so tests can tell values passed through the environment from argv. Saves its `sh -c` script to `$T/run-script`. Creates the `.partial-*` it is given in the directory mounted at `/dst`, like the backup copy. Exits with `STUB_RUN_RC`, or 1 when its arguments contain `STUB_RUN_FAIL` (only the first `STUB_RUN_FAIL_TIMES` times when that is set).
- **The host and the registry.** `version --format {{.Server.Version}}` (`engine_dns_warn`) answers `STUB_ENGINE_VERSION` (default `27.3.1`, which has the fix for CVE-2024-29018), or fails with `STUB_ENGINE_VERSION_RC`; any other `version --format` answers `STUB_PLATFORM` (default `linux/amd64`); `info --format` fills `{{.ID}}` with `STUB_DOCKER_ID` (default `daemon-1`) and `{{.Name}}` with `STUB_DOCKER_NAME` (default `docker-host`), or fails with `STUB_DOCKER_INFO_RC`; a `run` with `--entrypoint stat` (the wrapper on macOS reading the socket's group) prints `STUB_SOCKET_GID` (default 0) and `STUB_SOCKET_MODE` (default 660), or fails with `STUB_SOCKET_GID_RC`; `manifest inspect` publishes the image for the platforms in `STUB_MANIFEST_PLATFORMS`, or fails when it is unset; `pull` exits with `STUB_PULL_RC`; for a dev build's image (`fetch_dev_wrapper`), `image inspect --format {{json .RepoDigests}}` answers the name's digest `sha256:0…07`, and a `run --rm --entrypoint cat` of its `RELEASE` prints `VERSION=$STUB_DEV_VERSION`, of its `release/lolloctl-wrapper.sh` this repo's template (fails with `STUB_DEV_NO_WRAPPER` set); `inspect --format {{json .Mounts}}` (`check_mounts`) prints `$T/mounts.json`, or fails without it.
- **The browser's engine.** Starting it alone (`compose ... up -d ... lollo-browser-engine`) exits with `STUB_ENGINE_UP_RC`, or 1 for the projects listed in `STUB_ENGINE_UP_FAIL` (`lollo-<name>`, space-separated); `compose ... logs ... lollo-browser-engine` prints `$T/engine-logs`.
- **Images, volumes, pause.** `image inspect` answers a Compose-built image's config (fails with `STUB_IMAGE_RC`, or for an image in `STUB_IMAGES_MISSING`). `volume inspect` exits with `STUB_VOLUME_RC`, or 1 for a volume named in `STUB_VOLUMES_MISSING`. `compose pause` exits with `STUB_PAUSE_RC`. `restart --no-deps bff` exits with `STUB_RESTART_RC`.
- **Doc-tools resources.**
  - Networks live in `$T/networks` (`name label internal attached-ids`): `network ls/inspect/create/connect/disconnect/rm`, with `STUB_NETWORK_LS_RC`, `STUB_NETWORK_CREATE_RC` and `STUB_NETWORK_RM_RC`.
  - Tools volumes live in `$T/volumes` (`name tag complete in-use`, optionally a driver and an option count, which `volume inspect --format` reports): `volume ls/create/rm/inspect`, with `STUB_VOLUME_CREATE_RC`.
  - The shared project's Gotenberg exists once its `up` ran (`lollo_shared gotenberg` in `containers.txt`, id `gotenberg-id`; `STUB_SHARED_UP_RC`).
  - `build` exits with `STUB_BUILD_RC`; `create` answers `doc-tools-cid` (`STUB_CREATE_RC`); `cp` streams `TOOLS-TAR` (`STUB_CP_RC`).
  - A `run` mounting a tools volume answers the marker check from `$T/volumes`, or, for the fill, saves its stdin to `$T/fill-stdin` and marks the volume complete.
  - `ps -aq --filter label=lolloctl.doc-tools=fill` prints `$T/fill-containers`.

### dig, gh, secret-tool, security, uname, colima and ssh
- `dig` answers from `$T/dns.txt` lines of `name TYPE answer`.
- `gh auth token` logs `gh auth token`. It, `secret-tool` and macOS's `security find-generic-password` print `STUB_GH_TOKEN`, `STUB_SECRET_TOOL` and `STUB_SECURITY`, or fail like a logged-out tool.
- `uname -s` prints `STUB_UNAME_S` when set (`Darwin` for the wrapper on macOS); anything else is the real `uname`.
- `colima` logs `colima <args>`; `colima ssh-config --profile P` prints a config for the host `colima` (`colima-P` for another profile); `colima ssh --profile P -- test -d PATH` fails for a path under one of `STUB_COLIMA_UNSHARED`'s (space-separated), as a path the VM does not share; any call fails with `STUB_COLIMA_RC`.
- `ssh` logs `ssh <args>`. A tunnel (`-N`) writes its pid to `$T/tunnel.pid` and stays up until killed (or exits with `STUB_SSH_TUNNEL_RC`); `... test -S PATH` exits `STUB_SSH_TEST_RC` (default 0).
- `gh api PATH [--jq EXPR]` logs `gh api PATH` and answers from `$T/gh-api/<PATH with / as _>.json` (helpers `gh_api PATH JSON` and `release_assets REPO TAG NAME=DIGEST...`), through `jq -r` with `--jq`; a missing file fails like a 404.
- `gh attestation verify FILE --repo REPO` logs `gh attestation verify <file name> --repo REPO` and exits `STUB_GH_ATTEST_RC` (default 0).

## Helpers

### General
- `ctl` runs lolloctl, sets `$RC` and puts its output in `$OUT`.
- Asserts: `ok_rc`/`bad_rc`, `out_has`/`out_lacks`, `log_has`/`log_lacks`, `eq`.
- `calls` prints the Cloudflare calls (`METHOD PATH`), `body_of METHOD PATH` the last such call's body, `senv NAME KEY` a `stack.env` value.
- `added` makes a fresh `alfred` stack. `add` runs once per run for each starting state (everything under `$T`, and `CTL_DATA`); later tests that start from the same state get a copy, with the first test's `$T` replaced by theirs. The copy has the same secrets, so a test of what `add` itself does or makes, or of secrets differing, runs `ctl add`.
- `config_edit` applies a jq filter to the rendered config; `line_of TEXT` orders calls.
- `jq` is no stub, so the stubs' logs never see its arguments: `log_jq_argv` puts a wrapper first on `ctl`'s `PATH` that logs them to `$T/jq-argv.log`, then runs the real `jq`, for tests that a secret never reaches its argv.
- Toolbox tests run with `HOME=$T/u` (helper `tb`), so the real home is never read.

### Per feature
`check` needs each profile's service in `$T/compose-config.json`. Each feature has a helper to call before `added` (`*_config`) and one to call after it (`with_*`), and a `*_refused FILTER MESSAGE` that asserts `check` refuses the config edited by FILTER with MESSAGE.

| Feature | Helpers |
|---|---|
| vault | `vault_config` (also the notifications service), `with_vault` |
| notifications | `notifications_config` (the `lollo-notifications` service as Compose renders it; `vault_config` and `browser_config` call it), `notifications_refused` (with the vault on), `NS` (the jq path of the service), `with_profiles LIST` (alfred and `config.env` on LIST), `NOTIFS` (its expected tunnel rule) |
| pipelock | `pipelock_config`, `with_pipelock` (also set the app-server's proxy variables) |
| Gmail triggers | `triggers_config`, `with_triggers` (also place a placeholder `landing/executor/run.mjs` in the test's copy), `triggers_refused`; `state_elsewhere` (a `LETTA_STATE_DIR` outside `stacks/`), `installed_up` (a running stack with the executor installed), `partial_stream` (an installer tar missing a file) |
| news-radar | `news_radar_config`, `with_news_radar`, `news_radar_refused`, `MS` (the jq path of the service) |
| Outlook | `outlook_config`, `with_outlook`, `outlook_refused`, `OL` (the jq path of the service) |
| lollo host | `landing_config` (the `landing` service as Compose renders it; also places the placeholder executor), `LOLLO_ENV` (what every lollo service's environment renders to), `taken_lollos LABEL` (every lollo name `pick_lollo_hostname` tries), `with_all_lollos`, `lollo_refused`, `ingress` (the tunnel rules a call sent), `LANDING`/`LOLLO_404`/`LETTUCE_TAIL` (expected rules), `executor_cron_text`, `EXECUTOR_ARGS` |
| `mcp` | `mcp_answer JSON [GROUP]` (what the script would print), `MCP_ADD`/`MCP_REMOVE` (document tools) and `VAULT_ADD`/`VAULT_REMOVE` (its `exec` calls as `calls.log` shows them; the News Radar group's are the same with `news-radar`; `BROWSER_ADD`/`BROWSER_REMOVE` the browser's), `OUTLOOK_ADD` (Outlook's), `with_docs_and_vault` (both profiles on for alfred), `bff_restarts` (the BFF's lone restarts) |
| doc-tools | `docs_config [NAME]`, `with_docs` (also write `$T/shared-config.json` from the flags of the real `compose/shared/gotenberg.yml`), `docs_tree` (a `doc-tools/` to hash), `docs_tag` (the tag lolloctl computes), `docs_refused`, `tools_volume NAME COMPLETE [IN_USE]`, `CHECK_RUN`/`FILL_RUN` (their flags as `calls.log` shows them) |
| browser | `browser_config` (the engine, `lollo-browser`, pipelock on the `browser` network and the network, taken from a real render; also writes a placeholder `browser/engine/seccomp.json` in the test's copy), `with_browser` (also `lollo-pipelock`, with `pipelock_config`), `browser_refused`; `BE`/`BS` (the jq paths of the engine and `lollo-browser`) |
| code editor | `code_config` (the three services, networks and volumes as Compose renders them for alfred, taken from a real render), `with_code` (also sets the profile), `code_refused`; `CG`/`CE`/`CX` (the jq paths of the gate, the editor and the shell) |
