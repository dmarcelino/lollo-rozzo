# Spec Delta

## MODIFIED Requirements

### Requirement: New installs start with the agents' pipelock
The profile list a new install starts from SHALL contain `lollo-pipelock` and SHALL be a list `lolloctl` accepts as it is, and the host minimum it starts from (`REQUIRED_PROFILES`) SHALL contain it too. `lollo-pipelock` SHALL stay optional: an operator can remove it from `REQUIRED_PROFILES` in `config.env`, then from the default or a single stack's list with `lolloctl profiles`.

#### Scenario: A fresh install
- **WHEN** an operator runs `lolloctl init` where no `config.env` exists
- **THEN** the created `config.env` has a `PROFILES` line and a `REQUIRED_PROFILES` line that both hold `lollo-pipelock`

#### Scenario: The default list can run
- **WHEN** stacks are created from the default list without editing it
- **THEN** no command refuses the list for a missing or conflicting profile

#### Scenario: An operator who needs Telegram
- **WHEN** an operator removes `lollo-pipelock` from `REQUIRED_PROFILES` and runs `lolloctl profiles lucius` with the default list without `lollo-pipelock`, plus `telegram`
- **THEN** the list is accepted, `lollo-pipelock` is removed from `lucius` only, and every other stack keeps it

#### Scenario: Telegram while pipelock is required
- **WHEN** `REQUIRED_PROFILES` holds `lollo-pipelock` and the operator asks for a list without it
- **THEN** the command refuses, and says to remove `lollo-pipelock` from `REQUIRED_PROFILES` first

### Requirement: Existing installs keep their profile list
`lolloctl` SHALL NOT add `lollo-pipelock` to an install that already has a `config.env`, to its `REQUIRED_PROFILES`, nor to any stack's own list, on `init`, `up`, `apply` or `upgrade`. A list changes only through `lolloctl profiles`, `add --profiles`, or `apply` after an operator edited `stacks.conf` or `config.env`.

#### Scenario: Running init again
- **WHEN** `config.env` has `PROFILES=cloudflared,search` and the operator runs `lolloctl init`
- **THEN** `PROFILES` is unchanged, and no `REQUIRED_PROFILES` is written

#### Scenario: Starting an existing stack
- **WHEN** a stack's list has no `lollo-pipelock` and the operator runs `lolloctl up <name>`
- **THEN** the stack starts with its list unchanged
