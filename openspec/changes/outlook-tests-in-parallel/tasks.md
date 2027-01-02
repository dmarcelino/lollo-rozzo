# Tasks

The decisions are in `proposal.md` and `design.md`.

## 1. Four processes

- [x] 1.1 Add `pytest-xdist==3.9.0` to the `test` extra in `outlook/pyproject.toml`. Verify that the published image, built without `--target`, cannot import `xdist`.
- [x] 1.2 Pass `-n 4 --dist worksteal` for `outlook` in `tests/run-sidecar.sh`, before the caller's arguments, and say so in its header (design decision 1). Verify that `tests/run-sidecar.sh outlook -k paging` uses four processes, that adding `-n 0` uses one, that both report the same number of tests, and that shellcheck passes on the script.
- [x] 1.3 Run the Outlook pytest suite five times with four processes, in its container limited to four processors (`docker run --cpus 4`). Verify that each run passes all tests that `-n 0 --collect-only` lists. Repair a test that fails as design decision 2 says, and write in `design.md` which one and why.
- [x] 1.4 Say in `outlook/README.md`, "Build and test", that the tests run in four processes and how to get one. Verify with `node scripts/check-doc-links.mjs`.

## 2. In CI

- [x] 2.1 Run `tests/run-sidecar.sh outlook` once without arguments, `tests/run.sh outlook`, and `openspec validate outlook-tests-in-parallel --strict`. Verify that all pass.
- [ ] 2.2 Once the maintainer has agreed to the push, look at `sidecar (outlook)` on GitHub. Verify that it passes, and write its time and that of pytest in `design.md`. Above 5 minutes, say which phase sets it.

## 3. The test guidance

Only once `lean-pull-request-checks` is on `main` and this branch has taken it in.

- [x] 3.1 Give `outlook/README.md`, `outlook/AGENTS.md` and `outlook/signin/AGENTS.md` the wording of the other folders (design decision 3). Verify that `git grep -nE 'every check to run before you finish|Run them before changing' -- outlook` finds nothing, and that `node scripts/check-doc-links.mjs` passes.
