# Tasks

The decisions are in `proposal.md` and `design.md`. While working, run the named tests only; CI runs the rest.

## 1. Dev builds by hand

- [x] 1.1 In `ci.yml`, name the workflow in the concurrency group (design decision 2), with a comment that says why. Verify with a new `test_ci_*` test that the group holds `github.workflow` and `github.ref`.
- [x] 1.2 In `publish.yml`, remove the `pull_request` trigger and all that only served it, and correct the comments (design decision 1). Verify that `tests/run.sh test_publish_` passes with its tests changed as the design says, and that `grep -nE 'pull_request|head_ref' .github/workflows/publish.yml` finds nothing.
- [x] 1.3 Say "by hand" where the docs say that a pull request gets a dev build: `release/README.md` (the intro of `publish.yml`, "A dev build never writes to the repository", "Dev builds" with `gh workflow run publish.yml --ref <branch>`, "Build and test"), `CONTRIBUTING.md`, `AGENTS.md`, `ARCHITECTURE.md`, `docs/operations.md` and `lib/DESIGN.md`. Verify with `git grep -niE 'dev build' -- '*.md' ':!openspec'` that no sentence says otherwise, and with `node scripts/check-doc-links.mjs`.
- [x] 1.4 Change the trigger's text in `docs/diagrams/release-workflow.json` and export the SVG again, as `CONTRIBUTING.md` describes. Verify that the SVG shows the new text.

## 2. The CLI's tests in two parts

- [x] 2.1 Add `TEST_SHARD` to `tests/run.sh` and its header (design decision 3). Verify with new tests that the parts of 2 and of 3 together are the whole list with no test twice, that a pattern still applies, and that `3/2`, `0/2`, `1` and `a/b` exit 2 without running a test.
- [x] 2.2 Give `cli` its matrix in `ci.yml`, with the Node test in part 1. Verify with a new test that the matrix names each part once and that its size is the number in the command, and with `tests/run.sh test_ci_gate_`.
- [x] 2.3 Describe `TEST_SHARD` in `tests/README.md`, and correct `CONTRIBUTING.md` where it says what CI runs. Verify with `node scripts/check-doc-links.mjs`.

## 3. The test guidance

- [x] 3.1 Put the rule of design decision 4 in `CONTRIBUTING.md`, and its short form in `AGENTS.md` in place of "run every command in its Build and test". Verify that both name only commands that exist.
- [x] 3.2 Align the folder READMEs that say what to run before a change (`lib`, `tests`, `lollo-common`, `compose`, `code-server`, `landing`, `vault`, `gmail-triggers`, `news-radar`, `notifications`, `mail-screen`), and the last part of each folder's `AGENTS.md` pointer, with what `CONTRIBUTING.md` says about those pointers. Verify that `git grep -nE 'every check to run before you finish|run every command|run all eight|Run them before changing' -- '*.md' ':!openspec'` finds nothing, and that `node scripts/check-doc-links.mjs` passes.

## 4. Together

- [x] 4.1 Run `tests/run.sh test_publish_`, `tests/run.sh test_ci_`, the tests of `TEST_SHARD`, shellcheck on `tests/run.sh`, `node scripts/check-doc-links.mjs` and `openspec validate lean-pull-request-checks --strict`. Verify that all pass.
- [x] 4.2 Once the maintainer has agreed to the push, look at this change's own pull request. Verify that only `CI` starts, that the two `cli` parts together report as many tests as `tests/run.sh` has, and write the time from the push to `ci-passed` in `design.md`. Above 5 minutes, name the job that sets it.
- [ ] 4.3 Once the maintainer has agreed, start a dev build by hand on this branch while its CI runs. Verify that both end, and that the build publishes its tag.

## Workflow follow-up

- After ten pushes to pull requests, compare their median with the 4.4 minutes expected.
- The next release tag is the first release without the trigger: look at its run.
