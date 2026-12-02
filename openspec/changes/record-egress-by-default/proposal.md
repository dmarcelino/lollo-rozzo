# Proposal

## Why

A turn that reads text a stranger wrote (a mail that sets off a Gmail trigger, a site News Radar reports on, a page read in a chat) runs with the agent's full tool set, and nothing in Lollo Rozzo can narrow that turn (`SECURITY_AUDIT.md`, SEC-101). What Lollo Rozzo can decide is where such a turn's traffic goes. Today a new install gets no egress control at all: `config.env.example` ships `PROFILES=cloudflared,search`, the vault, Google, Gmail triggers and News Radar all run without `lollo-pipelock`, and `lolloctl status` says nothing about it (SEC-106). A misled agent on a default stack reaches the internet, the Docker host, the LAN and cloud metadata addresses, and leaves no record.

This change does not contain the turn. It makes the recorded, LAN-closed exit what people get without choosing it, and tells operators of existing stacks what they are missing.

## What Changes

- **The default profile list is Lettuce's own suggested list plus the vault and pipelock.** `config.env.example` ships `PROFILES=cloudflared,google,search,codex,claude,lollo-vault,lollo-pipelock`, so `lolloctl init` on a new install starts with the agents' pipelock as their only way out.
  - `cloudflared,google,search,codex,claude` is the list upstream's `docker/.env.example` suggests. `codex` and `claude` only show a Settings section; `google` does nothing until a person connects an account.
  - `lollo-vault` gives each person the encrypted vault; `lollo-pipelock` records where agents connect and refuses private addresses.
  - The other extras (`lollo-gmail-triggers`, `lollo-news-radar`, `lollo-code-server`, `lollo-doc-tools`, `lollo-browser`) stay opt-in, as do upstream's `telegram`, `pi` and `images`.
- **A warning for stacks without it.** `lolloctl status`, `up` and `check` warn, once per stack, when a stack runs `lollo-gmail-triggers`, `lollo-news-radar`, `lollo-vault` or `google` without `lollo-pipelock`. The warning says what the stack lacks (a record of where agents connect, and refusal of the host's network) and how to turn the profile on. It only reports: it never stops a command, and it is not a `check_stack` rule.
- **Nothing is required and nothing is removed.** `lollo-pipelock` stays optional. A stack that needs Telegram, which cannot run beside pipelock yet, drops the profile with `lolloctl profiles` as today, and keeps every Lettuce feature. Existing installs keep their list: `init` never rewrites an existing `config.env`.
- **Documentation.** The README's setup step, the comment in `config.env.example`, `docs/egress-firewall.md` (on by default for new installs, how existing installs turn it on, what the default costs), `docs/operations.md`, and the security notes of `docs/gmail-triggers.md` and `docs/news-radar.md` say the same thing: pipelock records where agents connect and refuses private addresses; it does not stop data to a public site.

Not in this change: a restricted tool profile for triggered turns (needs letta-code), a hard requirement of pipelock for any profile, the Telegram conflict, port limits for `host.docker.internal` (SEC-114), and the other routes out that the audit found (SEC-103, SEC-111, SEC-115).

## Capabilities

### New Capabilities

- `stack/agent-egress`: how traffic leaves a stack's agents. The in-flight change `agents-leave-only-through-pipelock` introduces this capability; this change adds to it the default for new installs and the warning for stacks without the profile. Whichever change is archived first creates the main spec.

### Modified Capabilities

None.

## Impact

- **Code:** `config.env.example` (the `PROFILES` line and its comment); `lolloctl` (`egress_summary`, and calls to it from `up` and `check`); `tests/run.sh` (new `test_status_*`, `test_up_*`, `test_check_*` and `test_init_*` cases; the existing `test_status_says_nothing_of_pipelock_without_the_profile` stays true for a stack with none of the four profiles).
- **Docs:** `README.md`, `docs/egress-firewall.md`, `docs/operations.md`, `docs/gmail-triggers.md`, `docs/news-radar.md`, `lib/README.md` if it describes `status`. `CLAUDE.md` does not change: no directive's one-line form changes.
- **New installs:** from a clone, the first `lolloctl up` also builds the vault and pipelock images (pipelock from source), which takes longer; a release pulls them. A model server or SSH target on the LAN is refused until it is listed in `PIPELOCK_DIRECT`; a model server on the Docker host needs nothing. If pipelock stops, model calls and web requests stop until it restarts. `telegram` and `pi` cannot run beside `lollo-pipelock` yet, so an operator who wants either drops it with `lolloctl profiles`.
- **Existing installs:** no behaviour change. They see the new warning when a stack runs one of the four profiles without `lollo-pipelock`.
- **Upstream Lettuce:** untouched. No new overlay, network or seam.
