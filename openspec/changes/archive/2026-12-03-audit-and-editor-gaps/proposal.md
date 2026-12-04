# Proposal

## Why

The second security audit (`SECURITY_AUDIT.md`) found small gaps in what the operator relies on after a suspected injection, and in the code editor:

- **SEC-102.** `lolloctl audit` skips every `skills/.lolloctl.*` entry, and letta-code loads a `SKILL.md` inside one, so a hidden skill is never reported. A flood of entries pushes a real unknown skill past the scan's cap while the summary still says "nothing to report". The incident guide does not say what the audit leaves unread (mods, the memory repository's git config, other skill scopes, scheduled turns, hooks, permission modes, the shell container), that memory can hold code, or that a kept Google sign-in can have granted third-party access.
- **SEC-103 (small half).** Source Control runs git in the code editor's shell container, where a repository's own config runs commands (`core.fsmonitor`, filters, hooks, external diff). An agent can plant one in a workspace repository; it runs when the person opens the folder, from a container with a direct, unrecorded route out. The guides do not say that the shell is a second way out, or that agent code there can read what the person types in the terminal.
- **SEC-116 (detection half).** The BFF shares the agents' network namespace. While it restarts (`lolloctl mcp` restarts it alone), an agent process can take its port and receive the person's Lettuce requests. Nothing checks who holds the port afterwards.
- **SEC-117 (operator side).** `printable` escapes control and bidirectional characters, but not invisible ones (tag characters, zero-width characters, direction marks), so agent-written text can still hide words in the operator's terminal.
- **SEC-111, SEC-109.** Two guides claim more than is true: the egress guide says mail sent through Google Workspace is recorded (it is not: `google-mcp` has its own route out), and the doc-tools guide reasons about what Gotenberg can reach with services that are not on its network and leaves out the ones that are.

Each fix is small and none takes away anything people use.

## What Changes

- **The audit reads every entry of the skills folder.** The skills installer's temporary folder moves out of `skills/` (to lollo's own namespace, `/root/.letta/lollo/`), and the audit no longer skips `.lolloctl.*` entries; the installer also removes any `.lolloctl.*` leftovers in `skills/` from older versions, as part of its own namespace.
- **A cut-off listing is a finding.** When the scan leaves entries out because of its cap, the audit reports it as a finding, not a note, so the summary never says "nothing to report" over unread entries.
- **The incident guide states the audit's limits**: what it does not read, that memory holds code and that a restore brings back what is in memory and workspaces, that pipelock's receipts are not every host agents reached when the code editor or `google-mcp` is on, and a step to review Google's third-party access.
- **Source Control no longer runs a repository's own commands.** `shell-git` lists the repository's own config (local and worktree scope, includes followed) without running anything, and overrides every key that would run a command (fsmonitor, hooks path, ssh command, pager, ask-pass, credential helpers, GPG programs, `ext::` transport, filter, diff and merge drivers, external diff). Settings from the shell image's own config (Git LFS, for instance) stay. A repository whose `.git` points outside `/work` is refused. The terminal is unchanged.
- **The guides say what the shell is**: a second way out that pipelock does not record and that reaches the host's network, and a container where code an agent wrote can read what is typed in the terminal; credentialed work goes in `lolloctl toolbox`.
- **`status` checks who holds Lettuce's port**, and so does `lolloctl mcp` after it restarts the BFF: when the listener on the BFF's port is not a BFF process, it warns. It only reports.
- **`printable` escapes every invisible character**: Unicode format characters (zero-width characters, direction marks, the tag block, the rest of category Cf) besides the control and bidirectional characters it escapes today.
- **Two guides are corrected**: `docs/egress-firewall.md` (mail and attachments through Google Workspace are not recorded) and `docs/doc-tools.md` (what Gotenberg can reach on each stack's document network, and that it sees every stack's documents in transit).

Not in this change: the content classifier and the other unread load points (the rest of SEC-102), comparing skills that have upstream's names, hashing linked skills, the shell behind pipelock (the large half of SEC-103), a shorter Lettuce session (`SESSION_TTL_SECONDS`, until it is shown to cost people nothing), and one Gotenberg per stack (SEC-109).

## Capabilities

### New Capabilities

- `code-server/source-control`: what Source Control's git may run in the code editor's shell, and what it refuses.

### Modified Capabilities

- `cli/runtime-audit`: every entry of the skills folder is read; a cut-off listing is a finding; `status` and the BFF restart check who holds Lettuce's port; the incident guide states the audit's limits.
- `cli/terminal-output`: the characters `printable` escapes include every Unicode format character.

## Impact

- **Code:** `lolloctl` (`SKILLS_INSTALL`, `audit_collect`, `cmd_status`, `refresh_mcp_skill`), `lib/common.sh` (`PRINTABLE_JQ`), `code-server/editor/bin/shell-git`.
- **Tests:** `tests/run.sh` (`test_audit_*`, `test_skills_*`, `test_status_*`, `test_printable_*`, `test_mcp_*`); `code-server/editor/tests/test.sh`; `scripts/code-server-e2e.sh`, whose planted `core.fsmonitor` and pre-commit hook must no longer run from Source Control.
- **Docs:** `docs/incident-response.md`, `docs/code-server.md`, `docs/egress-firewall.md`, `docs/doc-tools.md`, `docs/operations.md` (`status`), `code-server/README.md` and `code-server/DESIGN.md`, `lib/README.md` (the audit and `printable`).
- **People:** hooks a repository holds (husky, pre-commit) no longer run on commits made from Source Control; they still run on commits made in the terminal. A repository whose own config sets a filter or diff driver shows unfiltered content in Source Control. Existing stacks may see one finding for a leftover `.lolloctl.*` folder until the next `lolloctl skills`.
- **Operators:** names in `lolloctl` output that hold zero-width joiners (some emoji, some scripts) show escapes where they did not.
- **Upstream Lettuce:** untouched. No overlay, network or seam changes.
