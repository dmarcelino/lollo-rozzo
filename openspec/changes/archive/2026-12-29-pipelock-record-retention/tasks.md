# Tasks

## 1. Fewer idle entries

- [x] 1.1 Set `flight_recorder.completeness.heartbeat_interval: 15m` in `pipelock/pipelock.yaml` with the reason, and correct its comment on what pipelock deletes. Verify in `tests/run-pipelock.sh`, for both roles, that `pipelock check` accepts the written config and that the first line of a session records 900 seconds.
- [x] 1.2 Say in `docs/egress-firewall.md` how fast an idle and a busy stack's records grow, from a measurement with the new interval. Verify that `node scripts/check-doc-links.mjs` passes.

## 2. A crash is called a crash

- [x] 2.1 In `tests/run-pipelock.sh`, kill a throwaway pipelock, cut its last line off and start it again; keep copies in which the cut-off file is shortened, the cut-off file is rewritten at the same size, and a normally closed session is shortened. Verify that the report's findings are those in design.md.
- [x] 2.2 Recognise the pair of findings in `receipts_verify`, print the session, the time and the seal's limit, and go on to list the sessions; fail for everything else, with a message of its own for a crash that is not sealed yet. Verify with `test_receipts_*` cases that use the reports from 2.1 with made-up session ids: one crash, two crashes, a crash and other damage, each kind of tampering, an unknown finding, an unsealed crash.
- [x] 2.3 Explain the crash message in `docs/egress-firewall.md` and add the rule that unknown findings count as damage to `lib/README.md`. Verify that the documented output matches the test's.

## 3. Removing old sessions

- [x] 3.1 Parse `--prune <days>`, `--dry-run` and `--yes` in `cmd_receipts`, refuse them with a report file, and make the wrapper's `positional` skip the number. Verify with `test_receipts_prune_*` cases for bad values, and with a wrapper test that nothing is mounted for `--prune 90`.
- [x] 3.2 Work out the plan: the sessions that ended before the limit, never the newest, with their dates, size and what remains. Verify with cases for the spec's scenarios (several old ones, a long session, nothing old enough) and that `--dry-run` starts no writable container.
- [x] 3.3 Ask, or stop without a terminal unless `--yes` is given. Verify with cases for yes, no and no terminal.
- [x] 3.4 Write the script that sets sessions aside, puts them back and deletes them, with the checks on names, and run it between the two verifications under the lock. Verify by running the script itself in a temporary folder: files, link and `ael` folder move together; a bad name is refused; `pruning` goes back and `pruned` is deleted.
- [x] 3.5 Say in plain `receipts` when sessions are set aside. Verify with a case that has a leftover folder.
- [x] 3.6 Extend `tests/run-pipelock.sh` with a real removal while pipelock runs. Verify that the rest verifies then and after another restart, that the crashed session can be among those removed, and that a failed second verification puts everything back.
- [x] 3.7 Document it: help text, `docs/egress-firewall.md` (replacing "Receipts are never pruned" and the advice to delete the volume), `docs/operations.md`, `docs/incident-response.md` (do not prune before an incident is closed), `pipelock/README.md` and `lib/README.md` (the writable exception), `lib/operator-agents.md` (the person's), and Pipelock's line in `AGENTS.md`. Verify with `node scripts/check-doc-links.mjs` and the test that every command is in the operator guide's table.

## 4. Integration

- [x] 4.1 Run the checks of `lib/`, `pipelock/`, `release/` and `tests/` from their READMEs, the browser and egress acceptance suites, `shellcheck`, and `openspec validate pipelock-record-retention --strict`. Verify that all pass, on a Docker engine that runs no real stack.
- [x] 4.2 Copy a real stack's records to a throwaway volume, with the operator's agreement, and prune the copy. Verify that `receipts` names the known crash before, that the rest verifies after, and that the original is unchanged.
