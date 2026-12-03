# Spec Delta

## Purpose

States how traffic leaves a stack's agents: with the `lollo-pipelock` profile the agents' pipelock is the app-server namespace's only way out, every exit leaves a receipt, and the operator decides which private destinations agents may reach.

## ADDED Requirements

### Requirement: New installs start with the agents' pipelock
The profile list a new install starts from SHALL contain `lollo-pipelock` and SHALL be a list `lolloctl` accepts as it is. `lollo-pipelock` SHALL stay optional: an operator can remove it with `lolloctl profiles`.

#### Scenario: A fresh install
- **WHEN** an operator runs `lolloctl init` where no `config.env` exists
- **THEN** the created `config.env` has a `PROFILES` line that holds `lollo-pipelock`

#### Scenario: The default list can run
- **WHEN** stacks are created from the default list without editing it
- **THEN** no command refuses the list for a missing or conflicting profile

#### Scenario: An operator who needs Telegram
- **WHEN** an operator on the default list runs `lolloctl profiles` with the list without `lollo-pipelock`, plus `telegram`
- **THEN** the list is accepted, and `lollo-pipelock` is removed from every stack

### Requirement: The default list is Lettuce's suggested list plus the vault and pipelock
The default profile list SHALL be `cloudflared,google,search,codex,claude,lollo-vault,lollo-pipelock`: the list upstream Lettuce suggests in its example environment file, plus `lollo-vault` and `lollo-pipelock`. Every other profile SHALL stay opt-in, and the text beside the default SHALL name `telegram` and `pi` as profiles that cannot run with `lollo-pipelock` yet.

#### Scenario: The shipped default
- **WHEN** an operator reads the default list of a new install
- **THEN** it is `cloudflared,google,search,codex,claude,lollo-vault,lollo-pipelock`

#### Scenario: Extras stay opt-in
- **WHEN** a stack is created from the default list
- **THEN** it runs no Gmail triggers, News Radar, code editor, document tools or browser service

#### Scenario: Profiles that conflict are explained
- **WHEN** an operator reads the comment beside the default list
- **THEN** it names `telegram` and `pi`, says they cannot run with `lollo-pipelock` yet, and says to drop `lollo-pipelock` to use them

### Requirement: Existing installs keep their profile list
`lolloctl` SHALL NOT add `lollo-pipelock` to an install that already has a `config.env`, nor to any stack's own list, on `init`, `up`, `apply` or `upgrade`. Profiles change only through `lolloctl profiles`.

#### Scenario: Running init again
- **WHEN** `config.env` has `PROFILES=cloudflared,search` and the operator runs `lolloctl init`
- **THEN** `PROFILES` is unchanged

#### Scenario: Starting an existing stack
- **WHEN** a stack's list has no `lollo-pipelock` and the operator runs `lolloctl up <name>`
- **THEN** the stack starts with its list unchanged

### Requirement: lolloctl warns when a stack holding sensitive features has no pipelock
`lolloctl status`, `up` and `check` SHALL warn, once per stack per command, when the stack's profiles hold `lollo-gmail-triggers`, `lollo-news-radar`, `lollo-vault` or `google` and not `lollo-pipelock`. The warning SHALL name the stack, say that agents' connections are not recorded and that the host's network is reachable, and say how to turn the profile on.

#### Scenario: Gmail triggers without pipelock
- **WHEN** a stack's profiles are `cloudflared,search,google,lollo-gmail-triggers` and the operator runs `lolloctl status`
- **THEN** the output has one warning for that stack that names `lollo-pipelock` and `lolloctl profiles`

#### Scenario: The vault alone is enough
- **WHEN** a stack's profiles are `cloudflared,lollo-vault` and the operator runs `lolloctl check <name>`
- **THEN** the same warning is printed

#### Scenario: After starting a stack
- **WHEN** a stack's profiles are `cloudflared,search,lollo-news-radar` and the operator runs `lolloctl up <name>`
- **THEN** the stack starts and the warning is printed for it

#### Scenario: A stack with none of these features
- **WHEN** a stack's profiles are `cloudflared,search`
- **THEN** `status`, `up` and `check` print nothing about pipelock for it

#### Scenario: A stack with pipelock
- **WHEN** a stack's profiles hold `lollo-pipelock` and any of the four features
- **THEN** the warning is not printed

### Requirement: The missing-pipelock warning only reports
The warning SHALL NOT change a command's exit status nor stop it, and SHALL NOT be a rule of `lolloctl check`: a stack without `lollo-pipelock` passes `check` and starts with `up` exactly as before.

#### Scenario: check still passes
- **WHEN** a correct stack with `lollo-vault` and no `lollo-pipelock` is checked
- **THEN** `lolloctl check <name>` exits 0 and reports the stack as ok, with the warning

#### Scenario: A stack that needs Telegram
- **WHEN** a stack's profiles are `cloudflared,telegram,google` and the operator runs `lolloctl up <name>`
- **THEN** the stack starts, and the warning says that Telegram cannot run beside pipelock yet

### Requirement: The guides describe pipelock as a record, not a barrier
Every guide and message that this default or this warning adds or changes SHALL say that pipelock records where agents connect and refuses private addresses, and SHALL NOT say that it stops data from reaching a public site.

#### Scenario: The warning's wording
- **WHEN** the missing-pipelock warning is printed
- **THEN** it speaks of connections that are "not recorded", and does not say that data is protected or blocked with the profile on

### Requirement: The Docker host is a private destination the operator chooses
The agents' pipelock SHALL reach `host.docker.internal` only when `config.env`'s `PIPELOCK_HOST` is `yes`, when the setting is missing, or when a stack's own `PIPELOCK_DIRECT` lists it. A new install SHALL start with `PIPELOCK_HOST=no`. Any value other than `yes` or `no` SHALL be refused with a message naming both.

#### Scenario: A new install
- **WHEN** an operator creates stacks with `lollo-pipelock` from a fresh `config.env`, and an agent connects to `http://host.docker.internal:8000/`
- **THEN** pipelock refuses it as a private address and leaves a receipt

#### Scenario: A model server on the host
- **WHEN** the operator sets `PIPELOCK_HOST=yes` and runs `lolloctl up`
- **THEN** agents reach `host.docker.internal` through pipelock

#### Scenario: One stack only
- **WHEN** `PIPELOCK_HOST=no` and alfred's `stack.env` has `PIPELOCK_DIRECT=host.docker.internal`
- **THEN** alfred's agents reach the host and hal's do not

#### Scenario: A mistyped value
- **WHEN** `config.env` has `PIPELOCK_HOST=true`
- **THEN** `lolloctl up` refuses, naming `yes` and `no`

### Requirement: Existing installs keep reaching the Docker host
When `config.env` has no `PIPELOCK_HOST`, `lolloctl up` SHALL write `PIPELOCK_HOST=yes` into it once, and say once that this keeps `host.docker.internal` reachable as before and how to turn it off. It SHALL never change a `PIPELOCK_HOST` already set.

#### Scenario: Upgrading an install from before
- **WHEN** an install whose `config.env` has no `PIPELOCK_HOST` upgrades and `lolloctl up all` runs
- **THEN** `config.env` gets `PIPELOCK_HOST=yes`, one line explains it, and a model server on the host stays reachable

#### Scenario: Running up again
- **WHEN** the operator runs `lolloctl up` a second time
- **THEN** `PIPELOCK_HOST` is unchanged and the line is not printed

#### Scenario: An operator who closed it
- **WHEN** `config.env` has `PIPELOCK_HOST=no` and the operator runs `lolloctl up`
- **THEN** it stays `no`

### Requirement: Unenforced ports are named
An entry of `PIPELOCK_DIRECT` with a port SHALL still be accepted. With `lollo-pipelock`, `lolloctl status`, `up` and `check` SHALL say once per stack that such a port is not enforced and the host is reachable on every port.

#### Scenario: A NAS with a port
- **WHEN** alfred has `lollo-pipelock` and `PIPELOCK_DIRECT=nas.lan:8443`, and the operator runs `lolloctl status`
- **THEN** alfred starts as before and the output says the port of `nas.lan` is not enforced

### Requirement: An engine without the DNS fix is named
When a stack uses `lollo-pipelock` and the Docker Engine's version is older than the fix for CVE-2024-29018 (23.0.11 on 23.x, 25.0.5 on 25.x, 26.0.0 after; no 24.x), `lolloctl init`, `up`, `check` and `status` SHALL warn once per command that agents may reach outside DNS from the internal networks. The warning SHALL never stop a command or change its exit status.

#### Scenario: An old engine
- **WHEN** the engine reports version `24.0.9` and alfred has `lollo-pipelock`
- **THEN** `lolloctl status` prints the warning once, and `lolloctl check alfred` still exits 0

#### Scenario: A current engine
- **WHEN** the engine reports version `27.3.1`
- **THEN** no warning is printed

#### Scenario: No stack with pipelock
- **WHEN** no target stack has `lollo-pipelock`
- **THEN** no engine warning is printed, whatever the version
