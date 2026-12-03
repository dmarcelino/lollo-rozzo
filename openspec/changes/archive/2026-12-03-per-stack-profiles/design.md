# Design

## Context

See proposal.md (Why). Today one list, `config.env` `PROFILES`, is copied into every `stack.env` `COMPOSE_PROFILES`, and `check_stack` refuses any difference (`lib/common.sh`, the rule citing "all stacks share one image"). Most of the machinery already works on the stack's own list, because Compose reads it from `stack.env`:

| Already per stack | Reads the global list today |
|---|---|
| the Compose render, `check_stack`'s other rules, `profile_unmet` | `check_stack`'s equality rule, `require_config` (`cloudflared`) |
| tunnel routes (`route_stack`, `cf_tunnel_configure`) | `cmd_profiles` (one list written everywhere) |
| `stale_services`, `drop_mcp_group`, `sync_executor`'s install | `cmd_profiles`' executor loop (`executor_wanted "$new"`) |
| `sync_doc_tools`' per-network loop, `up_stack`'s doc-tools and browser steps | `sync_doc_tools`' outer gate and current volume |
| | `cmd_add` (`write_new_stack_env`, MCP and Google reminders, landing check), `cmd_mcp`, `apply_report`, `cmd_restore`'s warning, `cmd_init`'s engine DNS warning, `notify_route_reminder`, `cmd_remove`'s Google reminder |

Upstream Lettuce at `v0.50.3-letta_0.34.70` builds the app-server with fixed build args (`LETTA_CODE_VERSION`, `CODEX_VERSION`, `GH_VERSION`, `CLAUDE_CODE_VERSION`) and tags it by release; `COMPOSE_PROFILES` reaches only the BFF (`LETTA_MODE`) and the `profiles:` keys. So two stacks with different lists share the image safely.

## Goals / Non-Goals

**Goals:**
- One place resolves a stack's list; every reader goes through it or through `stack.env`.
- A change to one stack's list checks, writes, routes and restarts that stack only.
- Today's single-list behaviour is exactly what an install gets until it uses a column.

**Non-Goals:**
- Per-stack host settings (`NEWS_RADAR_*`, the Google client, `config.env` `PIPELOCK_DIRECT`): a stack already has its own `PIPELOCK_DIRECT`, and nothing asks for the rest.
- A mechanical check that the app-server image does not depend on the profiles: the upgrade checklist and the seams table carry it (see Decisions).
- Changing how a running stack's containers follow its list: `up`, `stale_services` and the executor keep their logic.

## Decisions

### One resolver, `stack_profiles NAME`
It returns the stack's `stacks.conf` column when there is one, else `config.env` `PROFILES`. `stack.env` `COMPOSE_PROFILES` stays the resolved copy Compose reads; `check_stack` compares the two. Everything that needs "this stack's desired list" calls `stack_profiles`; everything that needs "what this stack runs" keeps reading `stack.env`.
- *Alternative:* resolve at render time and drop `COMPOSE_PROFILES` from `stack.env`. Rejected: `compose` runs under `env -i` with `--env-file`, many readers and tests use `stack.env`, and a hand edit of `stacks.conf` would change a running stack's next render silently instead of going through `apply`'s check and plan.

### The own list lives in `stacks.conf`, as a full list
Confirmed in exploration: `stacks.conf` already says who has a stack, and `apply` makes stacks match it, so "hal has the code editor" sits beside "hal may sign in". A full list means one line says what the stack runs.
- *Alternative:* a marker in `stack.env` (`PROFILES_OWN=yes`). Rejected: hidden in a secrets file, invisible to `apply`.
- *Alternative:* `+x,-y` relative to the default. Rejected: reading a stack's features needs two files, and a removal relative to a moving default confuses.
- `conf_entries` prints `<name> <emails> [<profiles>]`, normalising the third field with `normalise_profiles`; `conf_set NAME EMAILS` keeps an existing third field; a new `conf_set_profiles NAME LIST|""` sets or drops it. Every caller of `conf_entries` that splits on spaces is adjusted (`apply`, `restore`, `apply_report`).

### `REQUIRED_PROFILES`, read through one helper
`required_profiles` returns `config.env` `REQUIRED_PROFILES` or `cloudflared` when missing. `require_config` refuses a minimum without `cloudflared`, but not a default below it: after an operator raises the minimum by hand, `profiles` must still load `config.env` to set the default. `require_minimum` checks a list against it, with one message (the missing profiles, `REQUIRED_PROFILES` as the reason, and that it is edited in `config.env`); `profiles`, `add` and `check_stack` call it. `normalise_profiles`, which `conf_entries` uses, does not, so `stacks.conf` still parses after the minimum is raised and `profiles <name> <list>` can repair each stack below it.
- *Alternative:* hard-code `lollo-pipelock` in the minimum. Rejected in exploration: a host whose one stack needs Telegram could not run it.

### `check_stack`'s rule changes from "equals the default" to "equals its resolved list"
The `--profiles` path (checking a list before writing it) is unchanged. Without it, `check_stack` refuses when `COMPOSE_PROFILES` differs from `stack_profiles NAME`, naming `lolloctl profiles <list>` for a stack that follows the default, `lolloctl profiles <name> <list>` for one with a column, or `lolloctl apply` for either. This keeps today's guarantee that a hand edit never starts a stack unchecked. The minimum is checked on the list under check, with `--profiles` or without.

### `cmd_profiles` works on a target set
Parsing: no argument shows; one argument is a new default; two are `<name>` and `<list>` or `default`. Both setting forms build a target set and run one shared sequence on it:

```
 targets:  profiles <list>         -> every stack without a column
           profiles <name> <list>  -> that stack (column set)
           profiles <name> default -> that stack (column dropped)

 1. ensure tokens and secrets            (targets)
 2. check_stack --profiles NEW           (targets; any failure: write nothing)
 3. write stack.env, then stacks.conf column or config.env PROFILES
 4. route_stack                          (default form: every stack, as today, so a
                                          re-run repairs routes; name form: that stack)
 5. up_stack                             (targets whose list changed)
 6. stale_services, executor, MCP drop   (default form: every stack, comparing what
                                          exists; name form: that stack)
 7. sync_doc_tools                       (host-wide, every run)
 8. reminders: Google URIs, MCP          (per stack, from its own list)
```

The default form also writes `config.env` `PROFILES` when no stack follows it, and says which stacks keep their own lists. `profiles <list>` with an unchanged default still routes every stack and restarts none, so `notify_route_reminder`'s advice stays valid; the reminder names the form matching the stack (`profiles <default>` or `profiles <name> <its list>`).

### `apply` writes lists, then lets its own `up` restart
After `add` and `users`, `apply` computes for each existing stack its resolved list; for each that differs from `stack.env`, it runs `check_stack --profiles`, writes `stack.env` and routes the stack. A stack that fails is recorded in `failed` and keeps its old list. New stacks get their column through `add --profiles`. The existing `up` loop then restarts every stack, as today, and a final pass removes stale containers, syncs executors, drops MCP groups and syncs the document tools for the changed stacks. `apply_report` stops comparing with `config.env` `PROFILES`; the plan lists `profiles <name>: gains X, loses Y`.

### Shared pieces follow "any stack"
`doc_tools_wanted` is true when any stack's `stack.env` list holds `lollo-doc-tools`; it replaces `has_profile "$(cfg PROFILES)" lollo-doc-tools` in `sync_doc_tools`' gate and its kept volume. `cmd_init`'s engine DNS warning runs when the default or any stack holds `lollo-pipelock`. `cmd_mcp all` registers each stack's own groups and refuses only when no target stack has any group.

### The upstream dependency becomes a seam
A row in CONTRIBUTING's [Upstream seams](../../../../CONTRIBUTING.md#upstream-seams): "the app-server image does not depend on `COMPOSE_PROFILES`; `codex` and `claude` are BFF flags only". The upgrade checklist gains the matching step: read the app-server's `build` and `image` in upstream's `compose.yml` and confirm no profile changes them.
- *Alternative:* render each stack and compare the app-server's `build`/`image` across stacks at `up`. Rejected for now: one more render per stack per `up` for a seam that changes only on an upgrade, which a person already reviews.

## Risks / Trade-offs

- [A stack with its own list misses a profile later added to the default, a safety one included] → `REQUIRED_PROFILES` is the tool for profiles every stack must have, and a raised minimum stops each stack that lacks it; `profiles <list>` names the stacks that kept their own lists.
- [`stacks.conf` becomes a place where lists are edited by hand] → `conf_entries` validates the column like the emails, `check_stack` refuses drift at `up`, and `apply --dry-run` shows the plan. The directive moves from "never edit by hand" to "only `stacks.conf`'s column and `config.env`, then `apply`".
- [An older `lolloctl` (`bin/lolloctl.previous`) stops on a three-field line] → only its `apply`, `restore` and anything reading `conf_entries`; the release notes say to run `lolloctl profiles <name> default` on every stack before going back.
- [`profiles <name>` restarts one stack while the shared Gotenberg changes] → `sync_doc_tools` already compares what exists; attaching or detaching one stack's network leaves the others connected.
- [About 50 `test_profiles_*` tests assume one list] → they keep passing for installs without columns, since the default form with no columns behaves as today; new tests cover the per-stack forms, and the few that assert "every stack" wording change with the messages.

## Migration Plan

No data migration: an install without `REQUIRED_PROFILES` and without columns behaves as today. To roll back, run `lolloctl profiles <name> default` for each stack with a column, then the previous `lolloctl`. `config.env.example`'s new key reaches only new installs.
