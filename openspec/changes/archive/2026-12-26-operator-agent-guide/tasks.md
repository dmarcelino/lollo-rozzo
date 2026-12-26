# Tasks

`tests/run.sh` needs GNU tools: run it on Linux or in CI, not on a plain macOS shell. Before starting, read `lib/README.md`'s "Rules", `release/README.md`'s "Rules" and "Writing docs" in `CONTRIBUTING.md`. Use only the placeholders (`alfred`, `hal`, `alfred@gmail.com`, `hal@example.com`, `example.com`) in the guide, tests and docs.

## 1. The guide's text

- [x] 1.1 Write `lib/operator-agents.md` following design.md's outline: the ownership first line with `@VERSION@`, the docs named as text under `@DOCS@` (no Markdown links), the never-open list (`.secrets/`, `stacks/*/stack.env`), the untrusted places and text (`stacks/*/state/` as a whole, backup directories, logs, `audit` findings, names from a stack), the files rule, the three-tier table of every `lolloctl help` command (design.md, "The tiers"), how to ask (exact command; `apply --dry-run` plan; the addresses before an `add`), never `--yes` or a piped answer, the forms that end, four typical tasks, "advice, not a boundary", and the `AGENTS.local.md` last line. Verify: `node scripts/check-doc-links.mjs` reports 0 problems, and `grep -o '@[A-Z]*@' lib/operator-agents.md | sort -u` lists only `@DOCS@` and `@VERSION@`.
- [x] 1.2 Add `test_operator_agents_guide_sorts_every_command` to `tests/run.sh`: take each command name from `usage` (the first word of each indented command line in its sections), and fail, naming it, when it is not in backticks in the guide's tier table; also fail if the guide's first line lacks the prefix `> Written by lolloctl (` or its last non-blank line does not name `AGENTS.local.md`. Verify: the test passes; it fails when a fake command line is added to a copy of `usage` (check by hand, then revert).

## 2. Writing the guide from init

- [x] 2.1 Add `write_agent_guide` to `lolloctl` (design.md, "One function writes the guide"): fill `@VERSION@` and `@DOCS@` (release: `vX.Y.Z` and the tag's docs URL, `main` for a `-dev.` version; clone: `a clone at $LOLLO_HOME` and `$LOLLO_HOME/docs`), refuse a result still holding `@[A-Z]*@`, keep a foreign `AGENTS.md` with a warning, write through a mode-600 temporary file and `mv`, make or keep the `CLAUDE.md -> AGENTS.md` symlink, warn on a foreign `CLAUDE.md`, return 0 after any warning, and never name `AGENTS.local.md`. Call it in `cmd_init` right after the data directory is made, before the first-run `die`. Verify: `shellcheck -x lolloctl lib/*.sh` is clean.
- [x] 2.2 Add tests in `tests/run.sh`: `test_init_writes_the_agents_guide` (a first run without `config.env` writes `AGENTS.md`, mode 600, first line names the clone, no `@` placeholder left, `CLAUDE.md` a symlink to `AGENTS.md`); `test_init_in_release_mode_writes_the_release_into_the_agents_guide` (`release_on`; the version and the tag's docs URL); `test_init_rewrites_its_own_agents_guide` (an older lolloctl-written file is replaced); `test_init_keeps_a_foreign_agents_guide` (an operator's `AGENTS.md` unchanged, warning names it, `init` goes on); `test_init_keeps_a_foreign_claude_md` (a regular `CLAUDE.md` unchanged, warning); `test_init_never_touches_agents_local_md` (an existing one byte for byte, and none created when absent); `test_status_does_not_write_the_agents_guide`. Verify: `tests/run.sh test_init_` and `tests/run.sh agents_guide` pass.
- [x] 2.3 Add `write_agent_guide` and `lib/operator-agents.md` to `lib/README.md`'s "Files" table, and a rule under "Rules", "lolloctl owns the data directory's agents' guide": only `init` and `_after-upgrade` write `AGENTS.md` and the `CLAUDE.md` symlink, from `lib/operator-agents.md`; a file lolloctl did not write is kept with a warning; `AGENTS.local.md` is never touched; the guide is about the lolloctl surface only and is advice, not a boundary; enforced by the tests above. Verify: `node scripts/check-doc-links.mjs` reports 0 problems.

## 3. Refreshing it on self-upgrade

- [x] 3.1 Call `write_agent_guide` as the first step of `cmd__after_upgrade`, before its `config.env` check. Verify: `shellcheck -x lolloctl` is clean.
- [x] 3.2 Add `test_after_upgrade_refreshes_the_agents_guide` (with `release_on` and a stubbed new version: `AGENTS.md` names it, `AGENTS.local.md` unchanged), `test_after_upgrade_keeps_a_foreign_claude_md_and_completes` (warning, `up` and `skills` still run, exit 0) and `test_after_upgrade_writes_the_agents_guide_without_a_config` (no `config.env`: the guide is written, nothing else runs). Verify: `tests/run.sh test_after_upgrade_` passes.
- [x] 3.3 Check the image needs nothing new: `lib/` is already copied by `release/lolloctl.Dockerfile` and allowed by its `.dockerignore`. Add to `test_publish_the_lolloctl_image_carries_the_wrapper_template`'s neighbourhood a test `test_publish_the_lolloctl_image_carries_the_agents_guide` that asserts `COPY lib /opt/lollo-rozzo/lib` and `!lib` are present. Verify: `tests/run.sh test_publish_` passes.

## 4. Docs for operators

- [x] 4.1 In `docs/operations.md`, add a section "Running it with your agent": what `AGENTS.md` and `CLAUDE.md` are, when lolloctl writes them, `AGENTS.local.md` for the operator's notes, that an existing file of theirs is kept, that it is advice and not a boundary, and a suggested guard in the agent's own permission settings (deny reading `.secrets/**` and `stacks/*/stack.env`, deny `lolloctl users`, `remove`, `restore`); going back with `bin/lolloctl.previous` leaves the newer guide until the next `init`. Add `AGENTS.md`, `CLAUDE.md` and `AGENTS.local.md` rows to "Files on the host". Keep the file name and existing headings. Verify: `node scripts/check-doc-links.mjs` reports 0 problems.
- [x] 4.2 In `README.md`'s "Installing and running it" index, add one line linking to the new section. Verify: `node scripts/check-doc-links.mjs` reports 0 problems and the anchor resolves.
- [x] 4.3 In `AGENTS.md` (which `CLAUDE.md` links to), add a directive under "The CLI": lolloctl owns the data directory's `AGENTS.md` (from `lib/operator-agents.md`, written by `init` and `_after-upgrade` only); keep its tier table in step with `lolloctl help`; never touch `AGENTS.local.md`; it stays on the lolloctl surface and is advice, not a boundary; link to the `lib/README.md` rule. Verify: `node scripts/check-doc-links.mjs` reports 0 problems.

## 5. Integration checks

- [x] 5.1 Run the full offline suite and the lint. Verify: `tests/run.sh` and the `shellcheck` command in `AGENTS.md`'s Commands pass.
- [x] 5.2 On a Docker engine that runs no real stack (tests/local-stack.md, stack `lollito`), run `./lolloctl init` in a clone and start Claude Code in `data/`. Verify: it loads the guide (ask it which commands it may run without asking, and check the answer matches the tier table), and `data/AGENTS.local.md` written by hand is still unchanged after a second `init`.

## Workflow follow-up

- Archive the change once it is merged and the review requirements are met.
