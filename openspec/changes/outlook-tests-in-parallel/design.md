# Design

## Context

See proposal.md for the reasons. The phases of the slowest measured job (503 seconds, 30 December 2026):

| Phase | Seconds |
|---|---|
| Building the `test` stage | about 45 |
| pytest, 2,161 tests in one process | 359 |
| The page's scripts and the memory test | about 10 |
| The sign-in browser's image: build and tests | about 95 |

- On a Mac the tests used 107 seconds of processor time for 169 seconds of tests. They wait for part of the time, so more processes help even when the processors are busy.
- No single test sets the time. The slowest file, `test_teams_tools.py`, takes 18.5 of the 169 seconds.
- Each test has its own `tmp_path` and its own service, and the container has no network.
- `tests/memory_downloads.py` measures memory in a container of its own, after pytest.

## Goals / Non-Goals

**Goals:**
- `sidecar (outlook)` under 5 minutes in CI.
- The same 2,161 tests, each run once.

**Non-Goals:**
- No change to what a test shows, and none to `outlook/src/`.
- No retry of a failed test: a test that fails only in parallel gets repaired.

## Decisions

### 1. `pytest-xdist` with four processes
`pytest-xdist==3.9.0` joins the `test` extra, pinned like the others. It is never in the published image, which is built from `base`. Renovate keeps it current with the other packages.

`tests/run-sidecar.sh` passes `-n 4 --dist worksteal` for `outlook`, before the caller's arguments. So `-n 0` after the folder's name still gives one process, for a debugger or to compare. `worksteal` lets a process that is done take tests from another, because the slow tests sit together in a few files.

*Alternatives:* `-n auto` starts a process for each processor, 18 on the Mac used here, in a container that shares Docker's memory; four is what was measured and what the runner has. Setting it in `pyproject.toml` would also apply to an editor that runs one test.

### 2. Tests that depend on time
Some tests give a slow screen or a deadline fractions of a second. Busy processors can make them fail. Such a test is changed to wait for its condition, or to a clock it controls, and not given a longer limit.

### 3. The docs wait for `main`
`outlook/README.md` says "Run them before changing this directory or `lollo-common/`", and the `AGENTS.md` pointers of `outlook/` and `outlook/signin/` say to run every check. All three take the wording that `lean-pull-request-checks` gives the other folders.

## Risks / Trade-offs

- [A test passes alone and fails beside others] → Three runs on a Mac passed. Task 1.3 repeats it on the slower runner.
- [The output of four processes is harder to read] → pytest prints each failure whole at the end, and `-n 0` is there.
- [The job takes longer than estimated] → Task 2.2 measures it. Above 5 minutes, the image tests of the sign-in browser can become a job of their own; that adds a job to `ci-passed`'s `needs`.

## Decisions during implementation

- **No test needed a repair** (decision 2). On 2 January 2027 the suite ran five times in its container with `--cpus 4`, in a Linux VM on a Mac: 2,161 passed each time, the same tests that `-n 0 --collect-only` lists, in 51 to 52 seconds.
- **One more check for the slower runner:** the suite in three parts at once, each with four processes on two processors. All 2,161 passed. It shows that no test needed a whole processor to itself there; it says nothing about the time on GitHub, which task 2.2 measures.
- **The whole `tests/run-sidecar.sh outlook`** took 149 seconds in that VM, with images partly built before, of which pytest took 54.
- **The docs came in the same step.** `lean-pull-request-checks` is on `main` (pull request 140) and this branch has it (`fa5536a`), so group 3 had nothing to wait for.
- **`mini-apps/` keeps the old wording** in its README and its `AGENTS.md`. It is outside this change.
