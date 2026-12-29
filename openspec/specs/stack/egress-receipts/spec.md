# stack/egress-receipts Specification

## Purpose

States how the signed records of a stack's pipelocks are kept over time: how often an idle pipelock writes, what `lolloctl receipts` says when a record is damaged, and how an operator removes old sessions without losing the proof the rest carry.

## Requirements

### Requirement: An idle pipelock writes little
Both the agents' and the browser's pipelock SHALL write their signed "still running" entry every 15 minutes. This interval SHALL NOT delay the receipt of a connection.

#### Scenario: Idle pipelock
- **WHEN** a pipelock runs for an hour and nothing connects through it
- **THEN** it writes no more than five "still running" entries

#### Scenario: Connection between two entries
- **WHEN** an agent connects to a site one minute after a "still running" entry
- **THEN** the receipt is written with the connection, not at the next entry

### Requirement: receipts tells a crash from other damage
`lolloctl receipts` SHALL report a session as cut off by a crash only when its last line is incomplete and the next session holds pipelock's valid signed seal for exactly that damage. When this is the only damage, the command SHALL list the sessions and succeed. For any other damage that pipelock reports it SHALL fail and say that the records do not verify.

#### Scenario: The Docker VM stopped abruptly
- **WHEN** a session's last line was cut off, pipelock has started again since, and the operator runs `lolloctl receipts alfred`
- **THEN** the output names that session and when it was cut off, lists every session, and the command succeeds

#### Scenario: The cut-off file was changed later
- **WHEN** the file of a session cut off by a crash was shortened or rewritten after pipelock sealed it
- **THEN** the command fails and says that the records do not verify

#### Scenario: A properly closed session was shortened
- **WHEN** a session that pipelock closed normally, and that a later session follows, has lost a receipt or part of a line at its end
- **THEN** the command fails and says that the records do not verify, and does not call it a crash

#### Scenario: A crash and other damage
- **WHEN** one session was cut off by a crash and another one is damaged in any other way
- **THEN** the command fails

#### Scenario: Pipelock has not started since the crash
- **WHEN** the newest session was cut off and no later session has sealed it
- **THEN** the command fails and says that the last session was cut off and is not sealed until pipelock starts again

### Requirement: receipts labels an end that nothing proves
When a session has lost only its closing lines (pipelock's seal of its end and the checkpoint after it), or whole lines at the end of the newest session, `lolloctl receipts` SHALL NOT fail, and SHALL show pipelock's label `VALID PREFIX, END UNPROVEN` for that session. Pipelock cannot tell it from a session that was killed.

#### Scenario: Only the closing lines are missing
- **WHEN** a session that pipelock closed normally has lost exactly its closing lines, and no receipt
- **THEN** the command succeeds, and the report labels that session `VALID PREFIX, END UNPROVEN`

### Requirement: The crash report says what it proves
For each session cut off by a crash, `lolloctl receipts` SHALL give the session and the time of its last write, and SHALL say that whatever pipelock was writing at that moment is lost. It SHALL say that the seal shows the file has not changed since pipelock started again, not that the crash was an accident.

#### Scenario: Reader looks into an incident
- **WHEN** an operator reads the report of a session cut off by a crash
- **THEN** it gives the time of the cut, and does not say that the crash was harmless or that nothing is missing

### Requirement: An operator can remove old sessions
`lolloctl receipts <name> --prune <days>` SHALL remove the sessions of the agents' pipelock that ended more than `<days>` days ago, and with `--browser` those of the browser's. It SHALL remove whole sessions only, from the oldest on, with no gap in what is left, and SHALL always keep the newest session. `<days>` SHALL be a whole number, 1 or more. It SHALL work while the stack runs.

#### Scenario: Old sessions are removed
- **WHEN** a stack has sessions that ended 120, 100 and 10 days ago and one still running, and the operator confirms `lolloctl receipts alfred --prune 90`
- **THEN** the two oldest are gone, the other two remain, and `lolloctl receipts alfred` verifies them

#### Scenario: A session that ran for a long time
- **WHEN** a session started 200 days ago and ended 10 days ago, and the operator prunes at 90 days
- **THEN** the whole session is kept

#### Scenario: Nothing is old enough
- **WHEN** no session ended before the limit, or the only one that did is the newest
- **THEN** nothing is removed, and the command says so and succeeds

#### Scenario: The other pipelock's records
- **WHEN** the operator prunes without `--browser`
- **THEN** the browser's pipelock's records are unchanged

#### Scenario: A value that is not a number of days
- **WHEN** the operator runs `--prune 0`, `--prune -5` or `--prune` with a file name
- **THEN** the command prints its usage and changes nothing

### Requirement: Removing sessions never costs the proof of the rest
Before it removes anything, `--prune` SHALL verify all records and SHALL refuse when they do not verify; a session cut off by a crash, as reported above, SHALL NOT stop it. It SHALL verify the remaining records before it deletes the old ones for good, and SHALL put the old ones back when the remaining ones do not verify.

#### Scenario: Damaged records
- **WHEN** the records do not verify for a reason other than a crash, and the operator runs `--prune 90`
- **THEN** nothing is removed, and the message says to find out why first

#### Scenario: The rest does not verify
- **WHEN** the remaining records do not verify once the old sessions are set aside
- **THEN** the old sessions are put back and the command fails

### Requirement: An interrupted removal loses no session
When `--prune` is interrupted before it deletes the sessions it set aside, the next `--prune` SHALL put them back before it starts. Until then `lolloctl receipts` SHALL say that some sessions are set aside. When it is interrupted while deleting, the next `--prune` SHALL finish the deletion and SHALL NOT put back part of a session.

#### Scenario: Interrupted before the deletion
- **WHEN** lolloctl is stopped after it set old sessions aside, and the operator runs `--prune` again
- **THEN** those sessions are put back first, and the run starts over

#### Scenario: Interrupted during the deletion
- **WHEN** lolloctl is stopped after it verified the rest and began to delete, and the operator runs `--prune` again
- **THEN** what was left to delete is deleted, and the remaining records still verify

### Requirement: Removing sessions is the operator's decision
Before it removes anything, `--prune` SHALL show how many sessions it would remove, the dates they cover, the space this frees and what remains, SHALL say that they then exist only in earlier backups, and SHALL ask. `--dry-run` SHALL show the same and change nothing. Without a terminal it SHALL stop unless `--yes` is given. Nothing in lollo-rozzo SHALL remove sessions on its own, and the guide for an operator's own agent SHALL leave this command to the person.

#### Scenario: Dry run
- **WHEN** the operator runs `lolloctl receipts alfred --prune 90 --dry-run`
- **THEN** the plan is printed, and nothing is asked or changed

#### Scenario: No terminal
- **WHEN** `--prune 90` runs from cron without `--yes`
- **THEN** it changes nothing and says to use `--yes` or `--dry-run`

#### Scenario: The operator declines
- **WHEN** the operator answers anything but yes
- **THEN** nothing is removed

### Requirement: The guides say what the records cost and what removing them loses
The guide SHALL say how fast an idle and a busy stack's records grow, how to remove old sessions, and that no record can show that sessions were removed, so a backup is the only copy of what they held.

#### Scenario: Reader wants to free space
- **WHEN** an operator reads the guide's part on receipts
- **THEN** it gives the `--prune` command, tells them to back up first, and does not say that receipts can never be removed
