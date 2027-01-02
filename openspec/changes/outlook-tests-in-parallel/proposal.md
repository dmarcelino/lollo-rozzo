# Proposal

## Why

`sidecar (outlook)` is the longest CI job on the Outlook branches: 6.0 minutes in the median of 16 runs, and up to 8.4. About 6 of those 8.4 minutes are one pytest process that runs 2,161 tests one after another, on a runner with four processors. Once `lean-pull-request-checks` has shortened the rest, this job alone would keep the checks above 5 minutes.

## What Changes

- **The Outlook tests run in four processes**, in CI and on a developer's machine. The same tests run, in the same job.
- **The Outlook docs follow the new test guidance** of `lean-pull-request-checks`: the tests around a change while working, and the whole suite once before a push.

Measured on a Mac on 2 January 2027, outside Docker: 46 seconds with four processes, for tests that take 169 seconds together. Three runs in a row passed. In CI the job should go from about 8.4 to about 4.5 minutes, which is an estimate.

Not built:

| What | Why |
|---|---|
| A second CI job for half of the tests | Four processes save more, without another runner or a second build of the image |
| Fewer tests | None was found to be redundant |
| A faster key derivation or a shared signing key in the tests | Together about 50 ms for a test that uses both. Worth a look only if the job stays too slow |
| The same for the other sidecars | Outside this branch. `sidecar (browser)`, with 437 tests in one process, is the next candidate |

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None. Only how the tests are run changes, so the change opts out of specs (`skip_specs`).

## Impact

- **Tests:** `outlook/pyproject.toml` (one more test dependency, `pytest-xdist`), `tests/run-sidecar.sh`, and any Outlook test that turns out to depend on another.
- **Docs:** `outlook/README.md`, `outlook/AGENTS.md` and `outlook/signin/AGENTS.md` where they say what to run.
- **Not touched:** `outlook/src/`, the published image, `ci.yml`.
- **Order:** the tests can change at once. The docs wait until `lean-pull-request-checks` is on `main` and this branch has taken it in.
