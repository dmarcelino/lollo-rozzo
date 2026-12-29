# Proposal

## Why

Pipelock's records grow without limit, and nothing can shorten them. Pipelock writes a signed "still running" entry every minute, so on an idle stack almost every record is one of these: about 2.3 MB a day for each pipelock, with two pipelocks in a stack that has the browser. The guide says old records can never be removed because that would break the chain. That is not so: each start of pipelock writes a chain of its own, and a trial on a copy of real records showed that the rest still verify once the oldest sessions are gone.

The same trial found that one crash makes `lolloctl receipts` fail for good. A Docker VM that stopped abruptly left a half-written last line, and since then the command ends with "the receipts do not verify" and lists no sessions, as it would after tampering.

## What Changes

- Both pipelocks write the "still running" entry every 15 minutes instead of every minute. Connections are recorded at once, as before.
- New: `lolloctl receipts <name> [--browser] --prune <days>` removes the sessions that ended more than that many days ago, oldest first and always whole. It verifies the records before it removes anything and the remaining ones before it deletes the old ones for good. `--dry-run` only shows the plan; `--yes` skips the question.
- `lolloctl receipts` names a session that a crash cut off, says from when, and goes on to list the sessions. It still fails for any other damage.
- The guides say how fast the records grow, how to remove old ones, and what a crash looks like.

## Capabilities

### New Capabilities
- `stack/egress-receipts`: how often an idle pipelock writes, what `lolloctl receipts` reports about damage, and how old sessions are removed.

### Modified Capabilities

None. "Every exit leaves a receipt" in `stack/agent-egress` stays as it is.

## Impact

- **Code:** `pipelock/pipelock.yaml`; `cmd_receipts`, `receipts_verify` and the help in `lolloctl`; the `receipts` case in `release/lolloctl-wrapper.sh`, which must not take the number of days for a file; the tests and the docker stub.
- **Images:** pipelock's changes, so an upgrade restarts both pipelocks of every stack once.
- **Docs:** `docs/egress-firewall.md`, `docs/operations.md`, `docs/incident-response.md`, `pipelock/README.md`, `lib/README.md`, `lib/operator-agents.md`, `AGENTS.md`.
- **Out of scope:** removing old records automatically, and changing pipelock itself.
