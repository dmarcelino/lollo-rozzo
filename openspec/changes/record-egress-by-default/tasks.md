# Tasks

`tests/run.sh` needs GNU `realpath`, `find` and `nproc`: run it on Linux or in CI, not on a plain macOS shell. Before starting, read the "Rules" of `lib/README.md` and "Writing docs" in `CONTRIBUTING.md`.

## 1. The default profile list

- [ ] 1.1 In `config.env.example`, set `PROFILES=cloudflared,google,search,codex,claude,lollo-vault,lollo-pipelock` and rewrite the comment above it: this is Lettuce's suggested list plus the vault and pipelock; what `lollo-pipelock` gives (a record of where agents connect, no route to private addresses); that a LAN model server or SSH target goes in `PIPELOCK_DIRECT`; that the other extras are opt-in; that `telegram` and `pi` cannot run with `lollo-pipelock` yet and need it dropped; that `lolloctl profiles` changes the list once stacks exist. No quotes or inline comments on the value. Verify: `grep ^PROFILES= config.env.example` prints the new list.
- [ ] 1.2 Add `test_init_starts_new_installs_with_pipelock` to `tests/run.sh`: remove the fixture's `config.env`, run `ctl init`, and assert the created file's `PROFILES` line equals the example's and holds `lollo-pipelock` and `lollo-vault`. Verify: `tests/run.sh test_init_starts_new_installs_with_pipelock` passes.
- [ ] 1.3 Add `test_default_profiles_can_run` to `tests/run.sh`: read `PROFILES` from `$ROOT/config.env.example` and assert that it equals the list in 1.1, that `normalise_profiles` accepts it, that `profile_unmet` prints nothing for it, and that it holds neither `telegram` nor `pi`. Verify: `tests/run.sh test_default_profiles_can_run` passes.
- [ ] 1.4 Add `test_init_keeps_an_existing_profile_list` to `tests/run.sh`: with the fixture's `PROFILES=cloudflared,search`, run `ctl init` and assert the line is unchanged. Verify: `tests/run.sh test_init_keeps_an_existing_profile_list` passes.
- [ ] 1.5 Update `README.md`: the setup step that quotes `PROFILES=cloudflared,search` (the new default, one sentence on what the vault and pipelock give, and the `PIPELOCK_DIRECT` note), and "Batteries included" (the vault and pipelock are on by default, the other extras are added with `lolloctl profiles`). Verify: `grep -n 'PROFILES=cloudflared,search\b' README.md` shows only the new list, and `node scripts/check-doc-links.mjs` reports 0 problems.
- [ ] 1.6 Add to the Lettuce upgrade checklist in `CONTRIBUTING.md` a line to compare the default with the list in upstream's `docker/.env.example` and decide on any difference. Verify: the line is in the checklist and `node scripts/check-doc-links.mjs` reports 0 problems.

## 2. The warning for stacks without pipelock

- [ ] 2.1 In `lolloctl`, add a readonly list of the four profiles (`lollo-gmail-triggers`, `lollo-news-radar`, `lollo-vault`, `google`) beside `egress_summary`, and extend `egress_summary`: for a stack without `lollo-pipelock` that holds any of them, print one `warn` line with the wording in `design.md` decision 5; add the Telegram clause with `EGRESS_GAPS_ISSUE` when the stack holds `telegram`; otherwise return silently as now. Read profiles only with `env_get` and `has_profile`; no Docker call on this path; never change the exit status. Update the function's comment. Verify: `shellcheck -x lolloctl lib/*.sh` is clean.
- [ ] 2.2 Call `egress_summary "$n"` after `info "$n: ok"` in `cmd_check` and after `up_stack "$n"` in `up_targets`. Verify: `shellcheck -x lolloctl` is clean and `tests/run.sh test_up_ test_check_` still passes.
- [ ] 2.3 Add tests to `tests/run.sh`, using `with_profiles`: `test_status_warns_without_pipelock_for_each_sensitive_profile` (one warning per stack for each of the four profiles, naming `lollo-pipelock` and `lolloctl profiles`); `test_check_warns_without_pipelock_and_still_passes` (`ok_rc`, `alfred: ok` and the warning); `test_up_warns_without_pipelock_and_still_starts`; `test_status_warning_names_telegram` (profiles with `telegram` and `google`); `test_status_no_pipelock_warning_with_the_profile`. Keep `test_status_says_nothing_of_pipelock_without_the_profile` unchanged: it covers a stack with none of the four. Assert in one of them that the warning has "not recorded" and has neither "protected" nor "blocked". Verify: `tests/run.sh test_status_ test_check_warns test_up_warns` passes.
- [ ] 2.4 If `lib/README.md` or `CONTRIBUTING.md` describes what `status`, `up` or `check` print about pipelock, add the new warning there and say it is not a `check_stack` rule. Verify: `node scripts/check-doc-links.mjs` reports 0 problems.

## 3. The guides

- [ ] 3.1 `docs/egress-firewall.md`: rewrite "Turning it on" so it says the profile is on by default for new installs and gives the steps for an existing install (`PIPELOCK_DIRECT` first, then `lolloctl profiles <current list>,lollo-pipelock`, then `lolloctl skills all`); state the default's costs in one place (first `up` from a clone builds the image, LAN destinations must be listed, pipelock down stops model calls and web requests); say that `host.docker.internal` is reachable on every port; describe the new warning and that Telegram stacks drop the profile. Keep the file name and every existing heading that `lolloctl` messages or tests cite. Verify: `grep -rn 'egress-firewall.md#' lolloctl lib docs README.md` anchors all resolve with `node scripts/check-doc-links.mjs`.
- [ ] 3.2 `docs/operations.md`: update the `lollo-pipelock` row of the profile table (on by default for new installs) and add the warning to the description of `status`. Verify: `node scripts/check-doc-links.mjs` reports 0 problems.
- [ ] 3.3 `docs/gmail-triggers.md` and `docs/news-radar.md`, security notes: add that a triggered turn runs with the agent's full tool set, that with `lollo-pipelock` its connections are recorded and the host's network is refused, and that without it neither holds, with a link to the egress guide. Do not say pipelock stops data to a public site. Verify: `grep -n -i 'pipelock' docs/gmail-triggers.md docs/news-radar.md` shows the new notes and no "prevents" or "blocks data" wording.

## 4. Integration checks

- [ ] 4.1 Run the whole offline suite and the lint the folder READMEs name: `tests/run.sh`, `shellcheck -x lolloctl lib/*.sh scripts/*.sh tests/run.sh tests/stubs/*`, `node scripts/check-doc-links.mjs`. Verify: all pass.
- [ ] 4.2 Run `openspec validate record-egress-by-default --strict`. Verify: it passes.
- [ ] 4.3 Review the staged diff for real names, domains, ids or paths before committing (`CONTRIBUTING.md`, "Sensitive data"). Verify: only the placeholders (`alfred`, `hal`, `example.com`) appear.

## Workflow follow-up

- Archive `agents-leave-only-through-pipelock` before this change, so the `stack/agent-egress` main spec exists when this delta is applied.
- Archive this change after review.
