# Tasks

## 1. Shared code and scaffolding

- [x] 1.1 Give `lollo_common.auth.Authenticator` an opt-in mode that admits any signed-in email (audience, issuer and key checks unchanged, `ALLOWED_USERS` still required for every other service); verify with tests in the Mini Apps suite and by running the seven suites that use `lollo-common`
- [x] 1.2 Scaffold `mini-apps/` (pyproject with the News Radar pins, Dockerfile with a `libs` stage that downloads htm 3.1.1 and Chart.js 4.6.3 from the npm registry and checks their SHA-512, `test` stage, non-root runtime, `.dockerignore`, package skeleton with `__main__` and settings); verify `docker build --target test mini-apps` succeeds and a wrong hash fails the build

## 2. Store and rules

- [x] 2.1 SQLite store: apps, versions (HTML, libraries, steps, data position, agent's name), grants, records (space, scope, person, collection, id, revision, JSON), snapshots, preview marker; verify with store tests
- [x] 2.2 Data API: `shared` and `mine` scopes, list/get/put/delete, revisions and conflicts, record size and nesting limits, the per-app data limit; verify tests cover every scenario of `mini-apps/data` that does not need the web layer
- [x] 2.3 Roles: owners from `ALLOWED_USERS` (read per request), grants per email lower-cased and exact, viewer/editor rights, deny by default, the app, grant and version limits; verify tests for each role against each operation
- [x] 2.4 Versions: create, save (private apps publish at once, shared apps make a draft), migration steps validated against the closed set, publish applying every step since the published version to `shared` and every `mine` after a snapshot, all or nothing, snapshot pruning to 10; verify the `mini-apps/versions` publish and step scenarios as tests
- [x] 2.5 Preview copy for a draft with steps (shared plus the owner's `mine`, migrated, writable, dropped on publish or the next save) and restore (same position keeps data; otherwise snapshot today, put back the latest snapshot at the target's position, refuse when none); verify the preview and restore scenarios as tests

## 3. Web layer, agent tools and folder docs

- [x] 3.1 App document builder: SDK and named libraries inlined after `<head>`, the sandbox CSP, served only for frame requests from the shell and only the version this person gets; verify tests for headers, inlining and refusals
- [x] 3.2 Shell page, `shell.js` and the `lollo` SDK: frame labels, message checks (own frame only, fixed calls), JSON API under `/a/<id>/api` with Fetch Metadata, Origin and CSRF checks, refresh on focus; verify app tests for the API and `node --test` for the shell's and SDK's message handling
- [x] 3.3 Pages: the Mini Apps area (owner's apps, shared with you), the manage page (sharing, publish with steps in plain words, versions with agent names as claims, restore with its warning, export, delete with its count), "no access" that names nothing, agent text escaped and cleaned with `one_line`; verify page tests for each role and form
- [x] 3.4 MCP tools at `/mcp` (create, save version, get, list, versions; no data or control tools; results with the URL and live/draft state; internal host only, no Origin); verify tool tests, including the refused saves
- [x] 3.5 `mini-apps/README.md` (files, how it plugs in, Rules, Build and test, upstream seams), `AGENTS.md` and a `CLAUDE.md` symlink; verify `node scripts/check-doc-links.mjs`

## 4. Stack wiring in lolloctl

- [x] 4.1 `compose/mini-apps.yml` (profile, image `${LOLLO_IMAGE_MINI_APPS:-lollo-mini-apps:local}`, `default` and `agents`, `mini-apps-data`, hardening, `CF_APPS_AUD`, `APPS_ORIGIN`, `ALLOWED_USERS`), the overlay in the `compose` wrapper's list, `release/images`, `NO_PROXY` in `compose/pipelock-proxy.yml`, `compose/README.md`; verify `tests/run.sh` render tests
- [x] 4.2 The apps host: `APPS_HOSTNAME` and `APPS_ORIGIN` picked like the lollo host, its policy (include everyone, Google only) and Access application through `cf_app_body`, its DNS record, made when a list first gains the profile (`add`, `profiles`, `apply`) before `check_stack`, kept in step by `route_stack`, deleted by `remove` in reverse order; stack names may not end in `-apps`; verify `test_add_`, `test_profiles_`, `test_apply_` and `test_remove_` tests assert the order
- [x] 4.3 Tunnel routes: `^/((a|static)/.*)?$` on the apps host to `lollo-mini-apps` with the profile, nothing else, `/mcp` and `/healthz` unmatched; the apps host in `LOLLO_DENY_HOSTS` via `stack_hosts`; verify route and deny-host tests
- [x] 4.4 `check_mini_apps` and its place in `check_stack`: hardened sidecar, only `default` and `agents`, only `mini-apps-data` at `/data`, audience `CF_APPS_AUD` (set, and different from `CF_LOLLO_AUD` and `CF_ACCESS_AUD`), origin `APPS_ORIGIN`, no profiles or proxy variables; `volume_users` keeps `mini-apps-data` to the service whatever the profiles; verify `test_check_mini_apps_*` tests and the row in CONTRIBUTING's check table
- [x] 4.5 MCP registration: a `mini-apps` group in `lolloctl mcp` and `lib/mcp-servers.mjs` (an `http` entry at `http://lollo-mini-apps:8000/mcp`), registered and dropped with the profile; verify `node --test tests/mcp-servers.test.mjs` and the `test_mcp_` tests
- [x] 4.6 Backup and remove: `mini-apps-data` in `BACKUP_VOLUMES`, `remove`'s notice of what goes with the stack, `backup/README.md`; verify `test_backup_` and `test_restore_` tests
- [x] 4.7 The landing page links to the Mini Apps area when the profile is on (the apps origin passed to `landing` only); verify `tests/run-sidecar.sh landing`
- [x] 4.8 `tests/run-sidecar.sh mini-apps`, a CI job in `.github/workflows/ci.yml` and in `ci-passed`'s `needs`, the commands block in AGENTS.md and CONTRIBUTING.md; verify `tests/run.sh test_ci_gate_`
- [x] 4.9 Renovate: custom managers for the htm and Chart.js pins and a `mini-apps-libs` kind in `scripts/renovate-post-upgrade.sh` that writes each new SHA-512 from the registry; verify `tests/run.sh test_post_upgrade_` and `renovate-config-validator --strict`
- [x] 4.10 lib docs: `lib/README.md` (the third host, the `mcp` group), `docs/cloudflare-setup.md` (the apps host, its open policy, what to check about Zero Trust users), `docs/operations.md` (the profile, files, the host); verify `node scripts/check-doc-links.mjs`

## 5. Agent skill

- [x] 5.1 `agent-skills/mini-apps/SKILL.md`: the one-file format, `lollo` SDK, scopes, libraries, migration steps, reading both shapes when no step fits, links, and that the person publishes, shares, restores and deletes; generic text; verify the `agent-skills` checks in its README's Build and test

## 6. Guides and architecture

- [x] 6.1 `docs/mini-apps.md` ("Using it", "Running it", "Security model": the sandbox, no network as far as the browser allows with WebRTC named, invitees and owners, drafts, what the agent cannot do) and a row in the README's extras table and `docs/user-guide.md`; verify `node scripts/check-doc-links.mjs`
- [x] 6.2 ARCHITECTURE.md, docs/architecture.md, CONTRIBUTING.md (per-profile table, lists of lollo services, upstream seams if any), AGENTS.md (a Mini Apps directive), `lollo-common/README.md` (the open mode), `landing/README.md`; verify `node scripts/check-doc-links.mjs`
- [x] 6.3 Diagrams: a Mini Apps flow diagram (archify `.json`, `.html`, `.svg`) linked from the guide and the folder README, and the new container, volume, host and routes in `lollo-rozzo-overview`; verify the files render and the links resolve

## 7. Integration checks

- [x] 7.1 Run every check: `tests/run.sh`, the shellcheck command, `tests/run-sidecar.sh mini-apps`, the eight `lollo-common` suites, `node --test tests/mcp-servers.test.mjs`, `node scripts/check-doc-links.mjs`, the Renovate validator, `openspec validate add-mini-apps --strict`; verify all pass, on the separate test VM and never on the live engine
- [x] 7.2 In a real browser, against the service with a stub sign-in: the app cannot read the shell or cookies, `fetch` and `window.open` are blocked, a direct visit to the document is refused, the SDK round-trips data, Chart.js and Preact render; verify by recording the results in the folder README's test notes

## Workflow follow-up

- Try the whole feature in a `lollito` stack through the Lettuce UI (tests/local-stack.md), on an engine that runs no real stack.
- Archive the change once it is reviewed and merged.
