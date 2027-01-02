# Proposal

## Why

The checks of a push to a pull request took 11.5 minutes in the median of 24 pushes from 26 to 30 December 2026, and more than 17 for one in ten. `publish.yml` runs all of `ci.yml` a second time and then builds a dev build on every push, whether or not anybody installs it. The two copies also compete for runners. The checks should take under 5 minutes, and never more than 10.

## What Changes

- **Dev builds start by hand only.** Opening a pull request or pushing to it no longer starts `publish.yml`. "Run workflow" on a branch still makes the same dev build, after every check. Releases do not change.
- **A dev build and the branch's own CI no longer cancel each other.** Both would be in one concurrency group, because `ci.yml` names it by branch only.
- **The CLI's tests run in two CI jobs**, each with half of them.
- **The test guidance asks for the tests around a change**, and leaves the full suites to CI. Today `AGENTS.md` and `CONTRIBUTING.md` ask for every command of a folder's "Build and test" each time, which is eight suites for `lollo-common/`.

Expected, calculated from the same runs: about 6.4 minutes with the first change, and about 4.4 with the split too, on branches without the Outlook sidecar.

Decided by the maintainer on 2 January 2027: dev builds start by hand, not by a label or on each push; and a fault in an image's build may show only after the merge.

Not built:

| What | Why |
|---|---|
| Fewer tests | The CLI's 887 tests are evenly quick, and none was found to be redundant |
| A nightly run | CI runs for each push to `main`, and a release tag runs everything |
| Splitting `sidecar (browser)` | It would save less than a minute more |

## Capabilities

### New Capabilities
- `supply-chain/pull-request-checks`: what runs for a push to a pull request, how the CLI's tests are spread, and what starts a dev build.

### Modified Capabilities

None. `supply-chain/release-integrity` holds as it is: `ci-passed` still waits for every CI job.

## Impact

- **Workflows:** `.github/workflows/publish.yml` (trigger, conditions, comments) and `ci.yml` (concurrency group, `cli` matrix).
- **Tests:** `tests/run.sh` gets `TEST_SHARD`; its `test_publish_*` tests change.
- **Docs:** `AGENTS.md`, `CONTRIBUTING.md`, `ARCHITECTURE.md`, `release/README.md`, `docs/operations.md`, `lib/DESIGN.md`, the release diagram, the folder READMEs that say what to run, and their `AGENTS.md` pointers.
- **The price:** a fault in an image's final build stage, or only on arm64, can reach `main`. The next dev build or release tag finds it, before anything is released. The checks still build each sidecar's `test` stage, and `doc-tools` on arm64.
- **Out of scope:** the Outlook sidecar's tests, a change of their own on the Outlook branch.
