# Design

## Context

See `proposal.md` for the motivation. What shapes the approach:

- `lolloctl init` copies `config.env.example` to a new instance and then stops so the operator can edit it (`cmd_init`). It never touches an existing `config.env`. So the example file is the default, and only for new installs.
- `egress_summary NAME` (in `lolloctl`) already speaks about pipelock in `status`: it returns silently when the stack has no `lollo-pipelock`, reports when pipelock runs, and warns when it does not. It "only reports, never stops status".
- `profile_unmet` (in `lib/common.sh`) refuses `telegram` together with `lollo-pipelock`, and `lollo-browser` without it. Nothing else depends on the profile.
- The project's rules that apply: profiles change only through `lolloctl profiles`, for every stack at once; `apply` never changes a profile; a new safety rule goes into `check_stack` with a `test_check_*` test; docs never claim more than is true about pipelock (it records, it does not stop data to a public site).
- The fixture in `tests/run.sh` writes its own `PROFILES=cloudflared,search`, so no existing test reads the example's value.
- Lollo Rozzo must not offer less than Lettuce: a stack that needs Telegram has to keep working.

## Goals / Non-Goals

**Goals:**

- A new install records where agents connect, and refuses the host's network, without the operator choosing it.
- An operator of an existing stack that holds secrets, Google access or triggered turns is told, where they already look, that the stack has no such record.
- No command starts failing, and no stack's profile list changes on its own.

**Non-Goals:**

- Narrowing what a triggered turn can do. That needs a permission mode in letta-code; this change limits and records where the turn's traffic goes.
- Requiring `lollo-pipelock` for any profile.
- Solving the Telegram conflict, limiting `host.docker.internal` to a port, or closing the other routes out (the code editor's shell, `google-mcp`, News Radar's own DNS lookups).
- A way to silence the warning.

## Decisions

### 1. Change the default in `config.env.example`, not in code

The example file ships the new list (decision 1a), and its comment is rewritten to say what is on by default, what is left out and why, and how to change it.

*Why:* it is the one place a new install's list comes from, it is visible to the operator before `init` continues, and it changes nothing for anyone who already has a `config.env`.

### 1a. The default is Lettuce's suggested list plus the vault and pipelock

`PROFILES=cloudflared,google,search,codex,claude,lollo-vault,lollo-pipelock`

- `cloudflared,google,search,codex,claude` is the list upstream's `docker/.env.example` gives as its example (commented out there, since upstream's own default is no profile at all; Lollo Rozzo needs `cloudflared`). Upstream's deployment table in `docs/CONFIGURATION.md` also names `images`; the example file does not, so it stays opt-in here.
- `lollo-vault` and `lollo-pipelock` are the two lollo extras that add a control and no new way for untrusted text to start or steer a turn.
- The list passes `normalise_profiles` and `profile_unmet` as written (checked by running both on it).

*Alternatives considered:*
- *Every supported profile on.* Rejected after checking the costs: `up` fails on hosts where Chromium's sandbox cannot start, the first `up` and the memory caps grow a lot, and a default install would get the code editor's shell, a route out that pipelock does not record (audit SEC-103), which works against this change's goal.
- *Only `cloudflared,search,lollo-pipelock`.* Smaller, but a new install would offer less than Lettuce's own suggested setup.

A default stack then holds `google` and `lollo-vault` together with `lollo-pipelock`, so it never shows the warning of decision 3.

### 2. A warning, not a requirement

`profile_unmet` is not changed. A stack without `lollo-pipelock` passes `check` and starts.

*Why:* a hard requirement would force a stack to choose between Telegram and Gmail triggers, which is less than Lettuce offers, and would stop existing stacks on the next `up`.

*Alternative considered:* require the profile with an explicit opt-out setting in `stack.env`. Rejected for now: it adds a setting and a second way to state a profile decision, for the same outcome as a warning. It becomes worth doing once Telegram can run beside pipelock, when the requirement could be unconditional.

### 3. Which stacks get the warning

A stack whose `COMPOSE_PROFILES` holds any of `lollo-gmail-triggers`, `lollo-news-radar`, `lollo-vault`, `google`, and not `lollo-pipelock`.

*Why these four:* the first two start turns on text a stranger can write; the last two put secrets and the person's mail within the agents' reach. A stack with only `cloudflared,search` has less to lose and would make the warning noise on every minimal install. `lollo-browser` already requires the profile.

The list lives in one place, as a readonly array beside `egress_summary` (for example `EGRESS_WARN_PROFILES`), read with the existing `has_profile`.

### 4. One function, three callers

Extend `egress_summary`: where it now returns silently for a stack without the profile, it first checks the four profiles and warns. `cmd_status` already calls it. Add a call after each stack in `cmd_check` (after `info "$n: ok"`) and in `up_targets` (after `up_stack`).

*Why `up` and `check` too:* `status` is not run by everyone, and `up` is the command an operator of an existing install runs after pulling a new version.

*Why not inside `check_stack`:* `check_stack` holds rules that refuse a stack. This is advice. Keeping it outside means `add`, `profiles` and `restore`, which call `check_stack`, do not print it mid-operation, and the rule "a new safety rule goes into `check_stack`" keeps its meaning.

The warning goes through `warn` (stderr, `warning:` prefix), reads only `stack.env` through `env_get`, makes no Docker or Cloudflare call, and never changes the exit status. With `all`, it prints once per stack.

### 5. The warning's wording

One line per stack, in the style of the existing ones:

> `alfred: agents' connections are not recorded and the host's network is reachable (no lollo-pipelock); turn it on for every stack with: lolloctl profiles <current list>,lollo-pipelock (docs/egress-firewall.md)`

When the stack holds `telegram`, a clause is added: Telegram cannot run beside pipelock yet, with the tracking issue (`EGRESS_GAPS_ISSUE`), so the operator is not sent to a command that will refuse.

The guide's file name `docs/egress-firewall.md` is cited, so it must not be renamed (the docs rule already says so).

*Why this wording:* it states the two things that are true with the profile (a record, no route to private addresses) and nothing more. It does not say "protected" or "blocked".

### 6. Documentation follows the default

- `README.md`, setup step: the example's list now includes `lollo-pipelock`; one sentence on what it gives and that a LAN model server goes in `PIPELOCK_DIRECT`.
- `config.env.example`: the comment above `PROFILES`.
- `docs/egress-firewall.md`: "Turning it on" becomes "on by default for new installs" plus how an existing install turns it on; the costs of the default in one place (first `up` from a clone builds the image, LAN destinations need listing, pipelock down stops model calls); `host.docker.internal` is reachable on every port; `lolloctl skills all` installs the `fetching-web-pages` skill, which the default does not do on its own.
- `docs/operations.md`: the profile table row and the new warning under `status`.
- `docs/gmail-triggers.md` and `docs/news-radar.md`, security notes: a triggered turn runs with the agent's full tool set; with `lollo-pipelock` its connections are recorded and the host's network is refused; without it neither holds.
- `lib/README.md`: only if it describes `egress_summary` or `status`' output.

No diagram changes: no container, network, volume or route is added or removed.

## Risks / Trade-offs

- **A new operator's LAN model server is refused** → the README step and the egress guide say to list it in `PIPELOCK_DIRECT` before the first `up`; pipelock's refusal already names the host in its receipt.
- **Slower first `up` from a clone** (the vault and pipelock images are built, pipelock from source) → stated in the guide; a release pulls the image.
- **Pipelock becomes a single point of failure on default installs** → `status` already warns when it is not running, and Docker restarts it.
- **The default makes `host.docker.internal` reachable on every port through pipelock** → without the profile the host is reachable anyway, so this is not worse; the guide says so. Limiting it is SEC-114, out of scope.
- **Operators read the default as protection against exfiltration** → every changed text says "recorded", and the spec holds the wording.
- **The warning cannot be silenced on a stack that needs Telegram** → it is one line and names the reason. Accepted until the Telegram conflict is solved.
- **Two changes introduce the `stack/agent-egress` capability** → `agents-leave-only-through-pipelock` should be archived first; this change's delta only adds requirements, so the order affects only which Purpose text creates the main spec, and both are the same.

## Migration Plan

Nothing to migrate. Existing installs keep their lists and gain a warning. To act on it: list LAN destinations in `PIPELOCK_DIRECT`, run `lolloctl profiles <current list>,lollo-pipelock`, then `lolloctl skills all`. To go back: `lolloctl profiles` with the list without it; the receipts stay on their volume.
