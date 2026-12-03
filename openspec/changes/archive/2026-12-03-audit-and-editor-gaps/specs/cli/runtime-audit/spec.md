# Spec Delta

## ADDED Requirements

### Requirement: Every entry of the skills folder is read
The audit SHALL treat every entry of the stack's global skills folder that is not one of lollo's skills, one of upstream's, or lollo's manifest file as an unknown skill, dot entries and `.lolloctl.*` entries included. The skills installer SHALL keep its temporary files outside the skills folder, and SHALL remove `.lolloctl.*` entries an older installer left in it.

#### Scenario: A skill hidden in a lollo-looking folder
- **WHEN** alfred's global skills hold `.lolloctl.x/SKILL.md`
- **THEN** `lolloctl audit alfred` lists `.lolloctl.x` as an unknown skill

#### Scenario: The installer leaves nothing in the skills folder
- **WHEN** `lolloctl skills alfred` runs, or fails part-way
- **THEN** no entry other than lollo's skills and its manifest is added to the skills folder

#### Scenario: A leftover from an older installer
- **WHEN** alfred's skills folder holds a `.lolloctl.abc123` folder and the operator runs `lolloctl skills alfred`
- **THEN** the folder is removed, and the next audit does not list it

### Requirement: A cut-off listing is a finding
When the scan leaves entries of a folder unread because of its caps, the audit SHALL report it as a finding that names the folder and how many entries were not read. The summary SHALL then count it, so it never says "nothing to report" over unread entries.

#### Scenario: A flood of entries
- **WHEN** alfred's skills folder holds 600 entries the operator accepted and one unknown skill sorted after them
- **THEN** the report has a finding that 100 or more entries of `skills` were not read, and the summary line says there are findings

#### Scenario: Nothing cut off
- **WHEN** every folder has fewer entries than its cap
- **THEN** no such finding is reported

### Requirement: lolloctl checks who holds Lettuce's port
`lolloctl status`, and `lolloctl mcp` after it restarts a stack's BFF alone, SHALL check that the process listening on the port the tunnel sends Lettuce's requests to is a process of the BFF's container. When it is not, they SHALL warn, naming the stack and saying that the person's Lettuce requests may reach something other than Lettuce and to run `lolloctl restart`. The check SHALL only report, and SHALL never stop the command.

#### Scenario: The BFF holds its port
- **WHEN** alfred's BFF is running and listening on its port, and the operator runs `lolloctl status`
- **THEN** nothing is printed about the port

#### Scenario: Another process took the port
- **WHEN** a process outside the BFF's container listens on the BFF's port in alfred's app-server namespace
- **THEN** `lolloctl status` warns for alfred and names `lolloctl restart alfred`, and exits as it would otherwise

#### Scenario: After a BFF-only restart
- **WHEN** `lolloctl mcp alfred` restarts the BFF and, within its wait, the listener on the port is not the BFF's
- **THEN** the same warning is printed

#### Scenario: The check cannot run
- **WHEN** the BFF container is not running or the check's read fails
- **THEN** `status` says the port could not be checked, and goes on

### Requirement: The incident guide states the audit's limits
The incident guide SHALL list what the audit does not read, SHALL say that an agent's memory can hold code and that a restored backup brings back what memory and workspaces hold, SHALL not call pipelock's receipts every host agents reached when the code editor or `google-mcp` runs, and SHALL include reviewing the Google account's third-party access among the steps after an incident.

#### Scenario: An operator follows the guide after an injection
- **WHEN** an operator reads `docs/incident-response.md` after `lolloctl audit` reported nothing
- **THEN** the guide tells them which places the audit did not read, that memory can carry code back after a restore, and to review the apps with access to the person's Google account
