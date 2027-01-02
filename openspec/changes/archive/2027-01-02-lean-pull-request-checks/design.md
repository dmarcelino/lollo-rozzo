# Design

## Context

See proposal.md for the reasons. What shapes the approach, measured on GitHub from 26 to 30 December 2026 (medians):

- `ci.yml` alone took 6.5 minutes on those pushes. Inside `publish.yml` the same checks took about 7.5, after waits of 40 to 95 seconds for runners. The image jobs then took about 4 minutes.
- A push used about 78 runner minutes: 31 for CI, 30 for the second CI, 17 for the images.
- `publish.yml` never cancels a run that has started, so a second push waited 6 and 10 minutes for the one before in two cases.
- `cli` takes 5.1 minutes, all but seconds of it in `tests/run.sh`, which runs 4 tests at a time on the runner. Results come evenly from start to end, so no slow test sets the time. The next longest job is `sidecar (browser)` with 3.9 minutes.
- `publish.yml` calls `ci.yml`, whose concurrency group is `ci-${{ github.ref }}` with `cancel-in-progress: true`. In a called workflow the `github` context is the caller's. For a pull request the ref is `refs/pull/<n>/merge`, so the groups differed. For a run by hand it is the branch, the same as for a push.

## Goals / Non-Goals

**Goals:**
- Under 5 minutes in the median from the push to `ci-passed`, and under 10 in 9 of 10 runs, on branches without the Outlook sidecar.
- The same checks before a merge, a dev build and a release as today.

**Non-Goals:**
- No change to what a release tag runs or publishes, or to the rulesets.
- No reuse of an earlier run's result for a dev build. It runs the checks itself, so that "after every check" needs no lookup that can go wrong.

## Decisions

### 1. Remove the `pull_request` trigger
`publish.yml` keeps `push: tags` and `workflow_dispatch`. With the trigger go the condition of `checks` (forks and Renovate), `github.event.pull_request.head.sha`, `github.head_ref` and the `pull_request` branch in `plan`. `SHA` is `github.sha`, and it is still passed to `ci.yml` as `ref`.

*Alternatives:* a `dev-build` label builds on each push to a labelled pull request, which keeps those slow and adds a trigger to guard. Building on each push but waiting for the first CI's result still takes about 10 minutes.

`test_publish_builds_only_this_repositorys_pull_requests_but_renovates` becomes a test that `publish.yml` has no `pull_request` or `pull_request_target` trigger, which says the same about forks and Renovate, and more. `test_publish_checks_and_builds_the_commit_it_publishes` changes with `SHA`.

### 2. The concurrency group of `ci.yml` names the workflow
`group: ci-${{ github.workflow }}-${{ github.ref }}`. In the called workflow `github.workflow` is the caller's name, so a push is in `ci-CI-…` and a dev build or release in `ci-Publish-…`. Two dev builds of a branch are already kept apart by the group of `publish.yml`.

*Alternative:* `github.run_id` for called runs. It needs a condition in the expression for the same result.

### 3. `TEST_SHARD=<part>/<parts>` in `tests/run.sh`
A variable beside `TEST_JOBS`, because the first argument is the pattern. It takes every `<parts>`-th test of the list, after the pattern. The list is sorted by name and the tests are evenly quick, so recorded times would add upkeep for nothing. Without it all tests run, as today.

The choice of tests goes into a function of its own, so that a test can compare the parts with the whole list without running them. A malformed value exits 2 like a bad `TEST_JOBS`.

`ci.yml` gives `cli` a matrix `shard: [1, 2]` and `fail-fast: false`. `node --test tests/mcp-servers.test.mjs` runs in part 1 only. The job keeps its name in `needs`, so `ci-passed` waits for both parts. A test reads `ci.yml` and checks that the matrix and the number of parts agree.

*Alternative:* three parts. `sidecar (browser)` then sets the time, so the third adds a runner for nothing.

### 4. One home for the test guidance
`CONTRIBUTING.md`, "Building and testing", holds the rule. `AGENTS.md` has its short form as a directive, and the folder READMEs keep the list of what covers what:

> - **While you work**, run only the tests for what you changed and for what the change could break: `tests/run.sh <pattern>`, `tests/run-sidecar.sh <dir> -k <pattern>`, and shellcheck on the scripts you changed. For docs, `node scripts/check-doc-links.mjs`.
> - **Before you push**, run the changed folder's own suite once. For `lollo-common/`, run the two sidecars closest to the change. Leave the whole of `tests/run.sh`, the other sidecars and the acceptance suites to CI, unless you changed that suite or what it tests directly.
> - **Before you merge** a change to a Dockerfile, `release/` or `publish.yml`, make a dev build: nothing else builds the published images before a release.
> - **Done** means that `ci-passed` is green. Say which tests you ran and what is left to CI. If it fails, run only the failing test.
> - **A new test** is for behaviour that none covers yet. Extend an existing one before adding a similar one. A safety rule still gets its `test_check_*` test.
> - **The checks of a push** should take under 5 minutes, and never more than 10.

The end-to-end scripts that CI does not run, and the Lettuce upgrade checklist, keep their own instructions.

## Risks / Trade-offs

- [An image's final stage breaks and nobody notices] → Accepted, see the proposal. The guidance asks for a dev build before such a merge, and a tag builds everything.
- [Agents run too little, and CI fails more often] → A failure shows in about 5 minutes and nothing merges without `ci-passed`.
- [A dev build runs the checks again] → Only when asked for. It costs its starter about 10 minutes and nobody else.
- [The expected times are calculated] → Task 4.2 measures them.
- [Open branches have the old `publish.yml`] → A pull request runs the workflow of its merge with `main`, so the trigger goes away once this is on `main`, unless the branch conflicts with it.
- [Branches add sidecars, such as Mini Apps, with the old wording] → Each corrects its own README and pointer when it takes in `main`.

## Decisions during implementation

- **`publish.yml`'s own group is `publish-${{ github.ref }}`.** Without pull requests, the event and the fork's repository in the old name served nothing: the ref already tells a tag from a branch. It also makes a run by hand on a release's tag (which `plan` refuses) wait for the release. In the old name the two had groups of their own, and the one started later would have ended the other's checks in `ci.yml`.
- **`plan` reads `GITHUB_REF_NAME`.** Its `BRANCH` variable held only `github.head_ref || github.ref_name`.
- **The trigger test reads the whole `on:` block**, not only the absence of `pull_request`, so any other new trigger fails it too.
- **The release diagram keeps its evidence at commit `af93117`.** archify verifies sources against a commit, and the new `publish.yml` is in none yet. The lines it cites for the changed steps are those that did not change (`workflow_dispatch`, the call of `ci.yml`). Pin it again once this is committed, as was done for earlier changes to it.
- **The pointers of all 18 folders changed**, not only those of the folders named in task 3.2: the sentence is the same in each, and the task's check looks at all of them.
- **`tests/README.md` asks for all of `tests/run.sh` after a change to how `run.sh` runs the tests.** That is the exception in decision 4 ("unless you changed that suite"), and this change is one.
- **The wording "a pull request's dev build" stays in `lolloctl help` and `lib/operator-agents.md`.** It says what such a build is of, not what starts it, and it ships to hosts.

## Measured

The first push of this change (2 January 2027, pull request #140): **4 min 37 s** from the push to `ci-passed`, all jobs passed. Only `CI` started, once. One run, not a median.

- `sidecar (browser)` set the time, with 4 min 27 s. The next ones were `cli (1)` with 2 min 46 s and `browser-acceptance` with 2 min 44 s; `cli (2)` took 1 min 48 s.
- The two `cli` parts reported 446 tests each, together the 892 that `tests/run.sh` has.

The second push, with a dev build started by hand 8 seconds later on the same commit: `CI` took 4 min 40 s and the build 9 min 11 s. Both passed, neither cancelled the other, and the build published `v0.6.0-dev.lean-ci.1` for both platforms.
