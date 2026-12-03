# Proposal

## Why

Every stack on a host runs the same profile list, so one person who needs the code editor (three containers, the shell capped at 8 GiB) or the browser (an engine capped at 2 GiB) makes every stack run it. With more sidecars, that costs real memory on a shared host. The reason profiles were global is gone: `check_stack` refuses a stack whose list differs from `config.env` because "all stacks share one app-server image, whose contents depend on `PROFILES`", but upstream Lettuce at `v0.50.3-letta_0.34.70` bakes both coding CLIs into the image and treats `codex` and `claude` as the BFF's feature flags only. The image no longer depends on the profiles.

## What Changes

- **A default list and per-stack lists.** `config.env` `PROFILES` becomes the default. A stack may have its own list instead, a full list that replaces the default (never a difference from it). A stack without one follows the default.
- **The own list lives in `stacks.conf`**, as an optional third column: `hal  hal@example.com  cloudflared,lollo-pipelock,lollo-code-server`. No column means the stack follows the default. `stack.env` `COMPOSE_PROFILES` keeps holding the resolved list, which is what Compose reads.
- **A host minimum, `REQUIRED_PROFILES`**, in `config.env`, edited by hand like `DOMAIN`. The default and every stack's list must contain it. `cloudflared` is always in it (it also sets Lettuce's sign-in mode); a `config.env` without the key means `cloudflared`. `config.env.example` ships `REQUIRED_PROFILES=cloudflared,lollo-pipelock`.
- **`lolloctl profiles`** gets per-stack forms:
  - `profiles` shows `REQUIRED_PROFILES`, the default, and each stack's list marked `default` or `own`.
  - `profiles <list>` sets the default, and checks and restarts only the stacks that follow it.
  - `profiles <name> <list>` gives one stack its own list (the `stacks.conf` column and `stack.env`), and checks and restarts that stack only.
  - `profiles <name> default` drops the column; the stack follows the default again.
- **`lolloctl add <name> <emails> [--profiles <list>]`** creates a stack with its own list.
- **`lolloctl apply` sets the lists**: each stack whose `stack.env` list differs from its resolved list (its column, else the default) gets it, after every such stack is checked; the plan says `profiles hal: gains lollo-code-server, loses search`. It never writes `PROFILES` or `REQUIRED_PROFILES`. **BREAKING** for the rule "apply never changes a profile".
- **`check_stack`** no longer requires every stack's list to equal `config.env` `PROFILES`. It refuses instead a list that lacks `REQUIRED_PROFILES`, and a `stack.env` list that differs from the stack's resolved list (a hand edit not yet applied), naming the command that brings it in step.
- **What stays shared stays shared.** The document tools' image, volume and Gotenberg run while **any** stack has `lollo-doc-tools`, and Gotenberg joins only those stacks' networks. The Google OAuth client, `NEWS_RADAR_*`, `config.env` `PIPELOCK_DIRECT` and `PIPELOCK_HOST`, and `LOLLO_DENY_HOSTS` (every stack's hosts) stay host-wide.
- **Every other reader of the global list goes per stack**: `add`'s MCP and Google reminders, `mcp all`, `apply`'s report, `restore`'s warning, `init`'s engine DNS warning, and the notifications route reminder.
- **`restore`** keeps `stacks.conf` in step as it does for the emails: a stack listed there gets its resolved list; a stack missing there gets a line with the backup's list, as its own list when it differs from the default.
- **Docs.** The "one app-server image" reasoning goes from `docs/architecture.md`, `lib/README.md` and CONTRIBUTING's `check_stack` table. The Lettuce upgrade checklist gains a check that the app-server image still does not depend on the profiles. `docs/operations.md`, `CLAUDE.md` and the guides that say "on every stack" change.
- **Compatibility.** Older `lolloctl` refuses a `stacks.conf` line with a third column, so `bin/lolloctl.previous`'s `apply` stops on a file that uses one (its other commands work). The release notes say so.

Not in this change: a profile difference (`+x,-y`) syntax, per-stack `NEWS_RADAR_*` or Google clients, a test stack without `cloudflared`, and the Outlook profile (on its own branch; it becomes one more per-stack choice once both land).

## Capabilities

### New Capabilities

- `stack/profiles`: which optional features each stack runs: the default list, per-stack lists in `stacks.conf`, the host minimum, the commands that set them, and the host-wide pieces they share.

### Modified Capabilities

- `stack/agent-egress`: "New installs start with the agents' pipelock" (the minimum ships with `lollo-pipelock`; dropping it for Telegram is now per stack, after removing it from the minimum) and "Existing installs keep their profile list" (`apply` and `stacks.conf` now set lists too; `REQUIRED_PROFILES` is never added to by `lolloctl`).

## Impact

- **Code:** `lolloctl` (`cmd_profiles` rewritten around one or many stacks, `cmd_add`'s `--profiles`, `cmd_apply` and `apply_report`, `write_new_stack_env`, `sync_doc_tools`'s gate, `cmd_mcp`, `notify_route_reminder`, `cmd_init`, `cmd_restore`, `usage`); `lib/common.sh` (`conf_entries`, `conf_set` keeping the column, a new column setter, `stack_profiles` resolving a stack's list, `required_profiles`, `normalise_profiles` against the minimum, `check_stack`'s rule, `require_config`); `config.env.example`; `tests/run.sh` (the `test_profiles_*`, `test_apply_*`, `test_add_*`, `test_conf_*`, `test_restore_*` and `test_check_*` cases that assume one list, plus new ones).
- **Docs:** `docs/operations.md`, `docs/architecture.md` (and its glossary), `lib/README.md`, `CONTRIBUTING.md` (the check table and the upgrade checklist), `CLAUDE.md` (the directive "Profiles change only through `lolloctl profiles`, for every stack at once"), and the guides that say a profile is on "every stack": `docs/doc-tools.md`, `docs/google-setup.md`, `docs/gmail-triggers.md`, `docs/news-radar.md`, `docs/code-server.md`, `docs/browser.md`, `docs/notifications.md`, `docs/egress-firewall.md`.
- **Existing installs:** no change until the operator uses a per-stack list: every stack follows the default, `REQUIRED_PROFILES` is `cloudflared`, and `stacks.conf` keeps its two columns.
- **Upstream Lettuce:** untouched. The new dependency, an app-server image that does not depend on the profiles, is an upstream seam and goes in CONTRIBUTING's list.
