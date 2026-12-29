# Design

## Context

See proposal.md for why. What shapes the approach, checked with pipelock 3.8.0 on copies of real records and on a throwaway instance:

- **A start of pipelock is a session with a chain of its own**: `evidence-<session>-<n>.jsonl`, `writer-<session>.lock`, and `ael/<run>/`, whose name is the `run_nonce` in the session's first line (in every session checked). `chain-link-<session>.json` is written by the *next* session and joins the two.
- **Dropping the oldest sessions leaves the rest valid.** With most of the sessions and their link files gone, `verify-receipt` exits 0. With one session missing in the middle it exits 1 (`dangling_link`). It works under a running pipelock, and its next starts link and verify as usual.
- **Pipelock seals a crash.** After an unclean stop, the next session writes a signed recovery seal in place of the link: the file's size and hash, and where the last whole line ends. `verify-receipt` then gives two findings, `corrupt_chain … torn JSONL tail` for the cut-off session and `attested_discontinuity` for the next one, and exits 1 for good. When the cut-off file is changed afterwards, the second finding becomes `invalid_recovery_seal`; a normally closed session that lost its end gives a torn tail and no seal.
- **`--json` is no help:** it gives one error text and no findings.
- `pipelock evidence expire` keeps these files on purpose, and `compact` works on one stopped session at a time and keeps the original.
- The records are in a Docker volume owned by the pipelock user. `receipts` reads it from a one-off container without network, read-only.

## Goals / Non-Goals

**Goals:**
- Anything unexpected in pipelock's report counts as damage, never as a crash.
- No moment at which stopping lolloctl loses a session that was to be kept, or leaves half of one.

**Non-Goals:**
- Trimming inside a session. One that runs for months goes as a whole once it has ended; at one entry every 15 minutes that costs little.
- Making removals visible in the records. Pipelock has no such entry, so the guide says it instead.

## Decisions

### The interval is set in the shipped config
`flight_recorder.completeness.heartbeat_interval: 15m` in `pipelock/pipelock.yaml`, for both roles. The entry proves that pipelock was up and that nothing is missing between two others, so 15 minutes is how closely a silent stop can be dated. An hour would save little more (from about 7% of today's volume to 2%) and quadruple that window. No setting for operators: nobody has asked for one.

### A crash is recognised from the pair of findings
`receipts_verify` reads the text report when `verify-receipt` fails. It is a crash only when every finding line is one of a pair, a torn tail in session A's last file and an `attested_discontinuity` that names A and the same file and position, and when the sessions listed as failed are exactly those A's. One unpaired or unknown line, or a report without findings, means "do not verify".

This depends on the wording of a pinned version. `tests/run-pipelock.sh` makes a real crash and each kind of tampering, so a pipelock upgrade that rewords the report fails in CI; on a host it would fail closed. The alternative, reading the seal ourselves, would mean checking its signature in Bash.

The three tries for a running pipelock stay, and only a report that is not a crash is retried. The command then succeeds: a crash is a fact about the past that no later run can mend, and a permanent failure would hide real damage. The seal's limit is stated in the output, since pipelock itself says that a seal does not prove an accident.

### `--prune` is an option of `receipts`
It works on the same volume, with the same `--browser` and the same checks, so it is no new command. It takes one stack: pruning evidence is not a thing to do to `all` by habit. It cannot be combined with a report file.

### What is old
A session's end is the time of its last write, which `receipts` already lists and `backup` and `restore` keep. Sessions are ordered by it, and those that ended before now minus the days are removed, except the newest one, which the next start of pipelock links to. Sessions that ended in the same second fall on the same side of the limit. Should the times mislead, the second verification finds the gap and the sessions go back.

### Set aside, verify, then delete
1. Take the stack's lock for `receipts` (`flock`, non-blocking), then put back or finish what an earlier run left.
2. Verify; list; show the plan; ask.
3. Move each old session's files, its link file and its `ael/<run>` folder to `/data/pruning/`, on the same volume, so each move is a rename.
4. Verify what is left in `/data/evidence`.
5. On success rename `/data/pruning` to `/data/pruned` and delete it. On failure move everything back.

The name says what an interrupted run was doing: `pruning` goes back, `pruned` is deleted. Copying and swapping the whole folder would need the space twice and would lose what a running pipelock writes meanwhile.

### A writable container, for this only
Steps 3 to 5 run in the same one-off container as the checks (no network, no capabilities, a read-only root), as the pipelock user, with the volume writable. That container could also reach the signing key, so the script is lolloctl's own text, takes the session names as arguments, and accepts only names of the form `proxy.run.<32 hex digits>`; `<run>` must be 32 hex digits too. The rule "nothing else mounts either volume but `backup` and `receipts`, read-only" gets this one written exception.

### The person's command
In `lib/operator-agents.md`, `receipts <name>` stays free to run, and `--prune` goes into "The person's": it deletes the only record of where agents connected. The wrapper's `positional` must skip the value of `--prune`, as it does for `--keep`, or it would take `90` for the report file and mount its folder.

## Risks / Trade-offs

- [Someone removes the traces of an incident] → Only the operator can, not the agents; the command asks, and the guide and the plan say to back up first. The incident guide says not to prune before the incident is closed.
- [No record shows that sessions were removed] → Already so today for anyone who can write to the volume; the guide says it.
- [Pipelock starts while sessions are being moved] → It links to the newest session, which is never moved.
- [A backup runs meanwhile] → They exclude each other with a lock (see the decisions below). A backup taken after an interrupted `--prune` may hold sessions in `/data/pruning`; after a restore, the next `--prune` puts them back.
- [Two starts of pipelock close together in time] → Covered by the second verification.

## Migration Plan

The change reaches a stack with the next release or development build: `up` recreates both pipelocks for the new config, which cuts the agents' connections for a few seconds. Existing records stay as they are. Rolling back needs nothing: the older version reads the same files, and reports a crash as before.

## Decisions during implementation

- **The number of findings must match.** Beyond the pairs, `receipts_crashes` compares the lines it recognised with the count pipelock prints. A finding in a form lolloctl does not know would otherwise be skipped instead of counted as damage.
- **An unsealed crash is only named for the newest session.** An older session with a torn line and no seal is damage: its successor should hold the seal. The message says "as after a crash", since nothing vouches for it yet, and the command still fails. While pipelock runs, the existing "pipelock is running" message comes first, because a half-read file looks the same.
- **Two crashes in a row stay a failure.** When the session that holds the seal is itself cut off, pipelock reports `invalid_recovery_seal` ("recovery successor unavailable, invalid, or already linked") for good. The same words cover tampering, and the spec asks for a valid seal, so `receipts` fails and `--prune` refuses. The guide says so.
- **A closed session that lost only its last two lines still passes.** Those are pipelock's seal of the end and a checkpoint; `verify-receipt --allow-prefix` then says `VALID PREFIX, END UNPROVEN`, as for a session that was killed, and lolloctl cannot tell the two apart. Losing one line, or any receipt, is found (checked: the link to the next session names the last receipt). The spec first asked for a failure here; the operator accepted the gap, since no receipt is lost, and the spec now says what the command shows instead. The guide already described this label.
- **Nothing old enough is answered before the verification.** Nothing would be removed, so a slow check is not worth waiting for; plain `receipts` is the command that reports damage.
- **No terminal and no `--yes` stops first,** before the leftovers of an interrupted run are touched, so that the command really changes nothing. `--dry-run` takes no lock and only reports leftovers.
- **Leftovers that exist in both places.** Another tool's copy, taken while sessions move, can hold one in `evidence/` and in `pruning/`. Putting back drops the second copy only when the two are the same, and otherwise stops; it never overwrites.
- **A session whose first line is lost** has no run id, so its `ael` folder cannot be found and stays behind. `verify-receipt` does not read that folder.
- **`--prune` takes a very large number of days** as "older than any record", instead of overflowing.
- **`tests/run-pipelock.sh` loads the receipts functions from `lolloctl`** and runs them on the real pipelock, rather than repeating their patterns, so an upgrade that rewords the report fails on the code itself.
- **The growth in the guide is measured with the new interval:** an idle pipelock of each role ran past its first entry (1.6 KB in the evidence file and 0.5 KB under `ael`), and 200 tunnels and 200 plain requests added about 3.5 KB each, `ael` included. The proposal's 2.3 MB a day counts the evidence file only; the guide says 3 MB for the old interval because it counts both.

From the code review:

- **A backup and a removal exclude each other.** The first version let them overlap, on the assumption that such a backup would hold the moved sessions in `/data/pruning`. It could miss them instead: a live copy counts vanished files as success, and `--prune` would then delete the only other copy. `--prune` stops when a backup is copying; the backup waits, since a nightly one must not fail for a removal that takes minutes. `restore` and `--prune` refuse to overlap.
- **The only session of a pipelock, cut off, is recognised too.** Pipelock then prints that session's error instead of the list of failed sessions. It is accepted only when the report covers one session, has one finding, and both give the same text.
- **Ctrl-C has a trap of its own.** With Docker 29.9 an interrupted `docker run` fails and `--prune` stopped already; the trap makes that independent of the Docker client, because going on would delete.
- **The guide keeps the "start over" steps,** only for records that never verify again and after a backup: `--prune` refuses those, and there would be no other way to free their space. Task 3.7 had them replaced by `--prune`, which covers every other case.

From the trial on a copy of a real stack's records (the signing key was not copied):

- `receipts` named the one known crash and accepted the rest. One removal kept the crashed session and a second one took it; both times the rest verified, and in the end with no finding left. The original's files had the same hashes, sizes and times afterwards. Nearly all of the time a removal takes is its two verifications.
