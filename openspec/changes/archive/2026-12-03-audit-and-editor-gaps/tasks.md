# Tasks

`tests/run.sh` needs GNU `realpath`, `find` and `nproc`: run it on Linux or in CI, not on a plain macOS shell. Docker suites never run beside live stacks; use a separate Colima VM. Before starting, read the "Rules" of `lib/README.md` and `code-server/README.md`, and "Writing docs" in `CONTRIBUTING.md`.

## 1. The audit reads every skills entry (SEC-102)

- [x] 1.1 In `lolloctl`'s `SKILLS_INSTALL`, create the temporary folder with `mktemp -d "$d/../lollo/.skills-tmp.XXXXXX"` (lollo's namespace; changed in review) and remove `"$d"/.lolloctl.*` before installing; correct the comment about dot directories. Verify: a `test_skills_` case with the docker stub shows the install command creates nothing under `skills/` but lollo's skills and the manifest, and removes a planted `skills/.lolloctl.abc123`.
- [x] 1.2 In `audit_collect`, drop `.lolloctl.*` from the unknown-skill skip list (keep `.lolloctl-skills`). Verify: `test_audit_reports_a_hidden_lolloctl_skill` (a `skills/.lolloctl.x/SKILL.md` is listed as an unknown skill) passes, and the existing `test_audit_` cases still pass.
- [x] 1.3 In `audit_collect`, turn each `more` record into a finding (not acceptable) that names the folder and the count. Verify: `test_audit_reports_a_cut_off_listing` (600 accepted entries and one unknown skill: a finding, and the summary says there are findings, exit 1) and a case with no cut-off (no such finding) pass.
- [x] 1.4 Update `lib/README.md` (the audit's rule: no skip list, cut-off listings) and the `cli/runtime-audit` wording in `CONTRIBUTING.md` if it lists what the audit skips. Verify: `node scripts/check-doc-links.mjs` reports 0 problems.

## 2. The incident guide and the two guide corrections (SEC-102, SEC-111, SEC-109)

- [x] 2.1 `docs/incident-response.md`: add "What the audit does not read" to step 1 (letta-code's mods, per-agent mods in memory, the memory repository's git config, project and agent skill scopes, scheduled turns in `crons.json`, hooks in the settings files, conversations' permission modes, `mcpServers` in the settings, coding CLIs' config and tools on `PATH`, the code editor's shell and `channel-gateway` containers); correct the receipts sentence (not every host when the code editor or `google-mcp` runs); in step 3, say memory can hold code and that a restore brings memory and workspaces back as they were; in step 4, add reviewing the Google account's third-party access. Keep the existing headings. Verify: `node scripts/check-doc-links.mjs` reports 0 problems and `grep -n 'third-party' docs/incident-response.md` finds the step.
- [x] 2.2 `docs/egress-firewall.md`: replace "mail sent through Google Workspace ... recorded but not stopped" with what is true (sent through `google-mcp`'s own route, not recorded; attachment fetches by URL too). Verify: `grep -n 'recorded but not stopped' docs/egress-firewall.md` no longer lists Google Workspace.
- [x] 2.3 `docs/doc-tools.md`: rewrite the "Gotenberg is the one container on every stack's network" paragraph (the vault is not on that network; each stack's app-server namespace is, including servers agents start without authentication; Gotenberg sees every stack's documents in transit; one per stack is a design change). Verify: `grep -n 'the BFF and the\s*vault' docs/doc-tools.md` finds nothing and `node scripts/check-doc-links.mjs` reports 0 problems.

## 3. Source Control runs no repository commands (SEC-103 small half)

- [x] 3.1 In `code-server/editor/bin/shell-git`, build the remote command as in `design.md` decision 3: refuse a git or common directory outside `/work`; list local and worktree config with includes, names only, NUL-separated; add a `GIT_CONFIG_COUNT/KEY/VALUE` override for each matching key, plus the fixed ones; refuse with a message naming a key that has no neutral value. Update the file's comment. Verify: `shellcheck -x code-server/editor/bin/shell-git` is clean.
- [x] 3.2 Add cases to `code-server/editor/tests/test.sh`, with real git in the test stage: each key of decision 3 planted in a repository's config (and one through an `include`) runs nothing on `status`, `diff` and `commit`; a global `filter.lfs` still applies; a `.git` file pointing outside `/work` is refused; a worktree inside `/work` works; the quoting of folders and arguments is unchanged. Verify: `tests/run-sidecar.sh code-server` passes.
- [x] 3.3 In `scripts/code-server-e2e.sh`, invert the Source Control assertions: the planted `core.fsmonitor` and pre-commit hook must not run from Source Control (commit still succeeds), and still run from the terminal. Verify: `scripts/code-server-e2e.sh --browser` passes in a separate VM.
- [x] 3.4 Update `code-server/README.md` (the "Source Control's git runs in the shell container" rule and the e2e description), `code-server/DESIGN.md` (point 4, a dated note), and `docs/code-server.md` (Source Control runs no repository hooks or drivers; the terminal does; the shell is a second way out outside pipelock that reaches the host's network; agent code can read what is typed in the terminal; use `lolloctl toolbox` for credentialed work). Verify: `node scripts/check-doc-links.mjs` reports 0 problems.

## 4. Who holds Lettuce's port (SEC-116 detection)

- [x] 4.1 In `lolloctl`, add a readonly BFF port constant used by `lib/cloudflare.sh`'s ingress, and `bff_listener NAME` as in `design.md` decision 4 (`compose exec -T bff` with a fixed read-only command, stderr through `inert_stderr`, parsing in lolloctl): prints `ok`, `other` or `unknown`. Verify: `shellcheck -x lolloctl lib/*.sh` is clean.
- [x] 4.2 Call it from `cmd_status` for each stack with a running BFF (warn on `other` naming `lolloctl restart <name>`, an info line on `unknown`), and from `refresh_mcp_skill` after the restart, retrying for up to 30 seconds. Never change the exit status. Verify: `test_status_warns_when_another_process_holds_the_bff_port`, `test_status_quiet_when_the_bff_holds_its_port`, `test_status_says_when_the_bff_port_cannot_be_checked` and `test_mcp_checks_the_bff_port_after_restart` pass with the docker stub answering each case.
- [x] 4.3 Update `docs/operations.md` (what `status` says about the port and what to do) and `lib/README.md`. Verify: `node scripts/check-doc-links.mjs` reports 0 problems.

## 5. `printable` escapes invisible characters (SEC-117 operator side)

- [x] 5.1 Extend `PRINTABLE_JQ` in `lib/common.sh` with the ranges in `design.md` decision 5, escaped as `\u{NNNN}` (five or more digits where needed); update its comment. Verify: `test_printable_escapes_format_characters` (tag characters, U+200B, U+200D, U+FEFF, U+061C) and the existing `test_printable_` cases pass, `Lúcio Café` unchanged.
- [x] 5.2 Add `test_printable_format_ranges_match_unicode`: when `python3` is present, compare the escaped ranges with every code point of category Cf in `unicodedata`; skip otherwise. Verify: it passes on CI.
- [x] 5.3 Update `lib/README.md`'s rule on text from containers. Verify: `node scripts/check-doc-links.mjs` reports 0 problems.

## 6. Integration checks

- [x] 6.1 Run `tests/run.sh`, the `shellcheck` command in `CLAUDE.md`, `tests/run-sidecar.sh code-server` and `node scripts/check-doc-links.mjs`. Verify: all pass.
- [x] 6.2 Run `openspec validate audit-and-editor-gaps --strict`. Verify: it passes.
- [x] 6.3 Review the staged diff for real names, domains, ids or paths before committing (`CONTRIBUTING.md`, "Sensitive data"). Verify: only the placeholders appear.

## Workflow follow-up

- Archive this change after review.
