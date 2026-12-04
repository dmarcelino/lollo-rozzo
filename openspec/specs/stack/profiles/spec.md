# stack/profiles Specification

## Purpose

Decides which optional features (Compose profiles) each stack on a host runs: a default list, a stack's own list in `stacks.conf`, a host minimum every list must hold, the commands that set them, and the pieces stacks share whatever their lists.

## Requirements

### Requirement: A stack runs its own list or the default
Each stack SHALL run exactly one resolved profile list: its own list from `stacks.conf` when its line has one, otherwise `config.env` `PROFILES`, the default. A stack's own list SHALL be a full list that replaces the default, never a difference from it. The stack's `stack.env` `COMPOSE_PROFILES` SHALL hold the resolved list.

#### Scenario: A stack that follows the default
- **WHEN** `config.env` has `PROFILES=cloudflared,lollo-pipelock,lollo-vault` and `stacks.conf` has `alfred  alfred@gmail.com` with no third column
- **THEN** `alfred`'s `COMPOSE_PROFILES` is `cloudflared,lollo-pipelock,lollo-vault`

#### Scenario: A stack with its own list
- **WHEN** `stacks.conf` has `hal  hal@example.com  cloudflared,lollo-pipelock,lollo-code-server`
- **THEN** `hal` runs the code editor and no vault, whatever the default holds

#### Scenario: Different stacks, different services
- **WHEN** only `hal`'s list holds `lollo-code-server`
- **THEN** `hal` runs `lollo-code-server`, `lollo-code-server-editor` and `lollo-code-server-exec`, and no other stack runs any of them

### Requirement: stacks.conf holds a stack's own list
A `stacks.conf` line SHALL be `<name> <emails>` or `<name> <emails> <profiles>`, where `<profiles>` is a comma-separated list `lolloctl` accepts. `lolloctl` SHALL refuse a line with more than three fields or a third field it does not accept, naming the line. `add`, `users`, `remove`, `profiles` and `restore` SHALL keep the column as they keep the emails: `users` never drops it.

#### Scenario: A malformed list
- **WHEN** a `stacks.conf` line's third field lists a profile twice
- **THEN** `apply` and `profiles` stop before changing anything and name the line

#### Scenario: Changing who may sign in
- **WHEN** `hal` has its own list and the operator runs `lolloctl users hal hal@example.com,lucius@example.com`
- **THEN** `hal`'s line in `stacks.conf` keeps its third column

### Requirement: A host minimum every list holds
`config.env` `REQUIRED_PROFILES` SHALL name the profiles the default and every stack's list must hold. It SHALL always contain `cloudflared`. A `config.env` without the key SHALL mean `cloudflared`. `lolloctl` SHALL NOT write the key in an existing `config.env`.

#### Scenario: A list below the minimum
- **WHEN** `REQUIRED_PROFILES=cloudflared,lollo-pipelock` and the operator runs `lolloctl profiles lucius cloudflared,telegram`
- **THEN** the command refuses, names `lollo-pipelock` as missing and `REQUIRED_PROFILES` as the reason, and changes nothing

#### Scenario: A minimum without cloudflared
- **WHEN** `config.env` has `REQUIRED_PROFILES=lollo-pipelock`
- **THEN** every command that reads `config.env` refuses it and says the minimum must contain `cloudflared`

#### Scenario: An existing install
- **WHEN** `config.env` has no `REQUIRED_PROFILES` and the operator runs `init`, `up`, `apply` or `upgrade`
- **THEN** the minimum is `cloudflared` and `config.env` still has no `REQUIRED_PROFILES`

#### Scenario: Raising the minimum by hand
- **WHEN** the operator adds `lollo-pipelock` to `REQUIRED_PROFILES` and a stack's list lacks it
- **THEN** `lolloctl up` and `lolloctl check` refuse that stack, name the missing profile and say to run `lolloctl profiles <name> <list>` (or `lolloctl profiles <list>` for a stack that follows the default)

### Requirement: New installs ship a minimum with pipelock
`config.env.example` SHALL ship `REQUIRED_PROFILES=cloudflared,lollo-pipelock`, with a comment saying that it is the host minimum, that `cloudflared` cannot leave it, and that a host whose stacks need `telegram` or `pi` removes `lollo-pipelock` from it first.

#### Scenario: A fresh install
- **WHEN** `lolloctl init` creates `config.env` from the example
- **THEN** it has `REQUIRED_PROFILES=cloudflared,lollo-pipelock`, and the default list holds both

### Requirement: The profiles command shows every list
`lolloctl profiles` with no argument SHALL print `REQUIRED_PROFILES`, the default and, for each stack, its resolved list marked `default` or `own`. It SHALL need only `config.env`, as today.

#### Scenario: Two kinds of stacks
- **WHEN** `alfred` follows the default and `hal` has its own list
- **THEN** the output shows the minimum, the default, `alfred` with the default's list marked `default`, and `hal` with its own list marked `own`

### Requirement: Setting the default changes only the stacks that follow it
`lolloctl profiles <list>` SHALL set `config.env` `PROFILES` and the lists of the stacks that follow the default, after checking each of them under the new list, and SHALL restart only those whose list changed. A stack with its own list SHALL keep its list and SHALL NOT be restarted.

#### Scenario: A new default
- **WHEN** `alfred` follows the default, `hal` has its own list, and the operator runs `lolloctl profiles cloudflared,lollo-pipelock,search`
- **THEN** `alfred`'s list becomes the new default and `alfred` is restarted, and `hal`'s list and containers are untouched

#### Scenario: A default below the minimum
- **WHEN** the new default lacks a profile of `REQUIRED_PROFILES`
- **THEN** the command refuses before writing anything

#### Scenario: One following stack fails its check
- **WHEN** one stack that follows the default fails its check under the new list
- **THEN** nothing is written, in `config.env` or in any stack

### Requirement: Setting a stack's own list changes only that stack
`lolloctl profiles <name> <list>` SHALL check the stack under the list, then write it as the stack's `stacks.conf` column and `stack.env` list, and restart that stack alone. `lolloctl profiles <name> default` SHALL drop the column and give the stack the default the same way.

#### Scenario: Giving one person the code editor
- **WHEN** the operator runs `lolloctl profiles hal cloudflared,lollo-pipelock,lollo-vault,lollo-code-server`
- **THEN** only `hal` is checked, written and restarted, its tunnel routes `/code-server/`, and no other stack's tunnel routes or containers change

#### Scenario: Back to the default
- **WHEN** the operator runs `lolloctl profiles hal default`
- **THEN** `hal`'s `stacks.conf` line has no third column, its list is the default, and the containers of the profiles it lost are removed

#### Scenario: An unknown stack
- **WHEN** the operator runs `lolloctl profiles nobody cloudflared`
- **THEN** the command refuses and changes nothing

### Requirement: Containers of a profile a stack lost are removed
Whenever `profiles` changes a stack's list, `lolloctl` SHALL remove that stack's containers whose profile is off, its lolloctl-registered MCP servers whose profile is off, and its executor when no profile needs it, as it does today. Each stack SHALL be judged by its own list only.

#### Scenario: One stack drops the browser
- **WHEN** `hal` drops `lollo-browser` while `alfred` keeps it
- **THEN** `hal`'s browser containers and `browser` MCP server are removed, and `alfred`'s stay

### Requirement: add can give a new stack its own list
`lolloctl add <name> <emails> [--profiles <list>]` SHALL create the stack with that list as its own, written to `stacks.conf` and `stack.env`, after the same checks as `profiles`. Without `--profiles` the stack SHALL follow the default.

#### Scenario: A stack for local tests
- **WHEN** the operator runs `lolloctl add lollito lollito@example.com --profiles cloudflared,lollo-pipelock`
- **THEN** `lollito`'s line in `stacks.conf` has `cloudflared,lollo-pipelock` as its third column and it runs no vault

### Requirement: apply brings each stack to its resolved list
`lolloctl apply` SHALL give each stack whose `stack.env` list differs from its resolved list that list, after checking every such stack, and its plan SHALL say, for each, which profiles it gains and loses. `apply` SHALL NOT write `config.env` `PROFILES` or `REQUIRED_PROFILES`.

#### Scenario: A column added by hand
- **WHEN** the operator adds `cloudflared,lollo-pipelock,lollo-code-server` as `hal`'s column and runs `lolloctl apply --dry-run`
- **THEN** the plan has a line `profiles hal: gains lollo-code-server, loses ...` and nothing changes

#### Scenario: Applying it
- **WHEN** the operator runs `lolloctl apply --yes` with that column
- **THEN** `hal` gets the list and is restarted, and no stack whose list did not change is restarted more than `apply`'s own `up` does today

#### Scenario: A column that fails its check
- **WHEN** a column holds `lollo-browser` without `lollo-pipelock`
- **THEN** `apply` refuses that stack's list, names the reason, and carries on with the other stacks, failing at the end as for any other step

### Requirement: A stack's list matches its resolved list before it starts
`lolloctl up` and `lolloctl check` SHALL refuse a stack whose `stack.env` list differs from its resolved list, naming both lists and the command that brings them in step. They SHALL no longer require a stack's list to equal `config.env` `PROFILES`.

#### Scenario: The default edited by hand
- **WHEN** the operator edits `config.env` `PROFILES` by hand and runs `lolloctl up alfred` for a stack that follows the default
- **THEN** `up` refuses and says to run `lolloctl profiles <the new list>` or `lolloctl apply`

#### Scenario: Stacks with different lists
- **WHEN** `alfred` follows the default and `hal` has its own, different list, both written by `profiles`
- **THEN** `lolloctl check alfred` and `lolloctl check hal` both say `ok`

### Requirement: Shared pieces run while any stack needs them
The document tools' Gotenberg, image and volume SHALL run while at least one stack's list holds `lollo-doc-tools`, and SHALL go when none does. Gotenberg SHALL join only the networks of stacks whose list holds `lollo-doc-tools`.

#### Scenario: One stack with the document tools
- **WHEN** only `hal`'s list holds `lollo-doc-tools`
- **THEN** Gotenberg runs and is attached to `hal`'s document network only, and no other stack has a document network

#### Scenario: The last stack drops them
- **WHEN** `hal`, the only stack with `lollo-doc-tools`, drops it
- **THEN** Gotenberg stops and the document networks and tools' volumes are removed

### Requirement: Host-wide settings stay host-wide
`config.env` settings SHALL apply to every stack whose list uses them: the Google OAuth client, `NEWS_RADAR_*`, `PIPELOCK_DIRECT` and `PIPELOCK_HOST`. The browser's and pipelock's denied hosts SHALL keep naming every stack's hosts, whatever each stack's list.

#### Scenario: Google on one stack
- **WHEN** only `hal`'s list holds `google`
- **THEN** `profiles` and `add` print the Google redirect URI for `hal` only

#### Scenario: Denied hosts
- **WHEN** `hal` has `lollo-browser` and `alfred` does not
- **THEN** `hal`'s browser still refuses `alfred`'s Lettuce and lollo hosts

### Requirement: restore keeps stacks.conf in step with the profiles
`lolloctl restore` SHALL give a stack that `stacks.conf` lists its resolved list, and SHALL give a stack it lacks a line with the backup's list, as its own list when it differs from the default, saying which it did.

#### Scenario: Restoring onto a host that lists the stack
- **WHEN** `hal` is listed with its own list and a backup with another list is restored
- **THEN** `hal`'s `stack.env` gets the `stacks.conf` list and `restore` says so

#### Scenario: Moving a stack to a new host
- **WHEN** `hal` is not in `stacks.conf` and its backup's list differs from the default
- **THEN** `stacks.conf` gets `hal`'s line with the backup's list as its third column

### Requirement: The guides describe per-stack profiles
The operations guide SHALL describe the default, a stack's own list, the minimum and each form of `lolloctl profiles`. No guide SHALL say a profile is on for every stack or for none, and none SHALL tell operators to edit a list in `stack.env`; editing `stacks.conf`'s column and `config.env` then running `apply` SHALL be documented.

#### Scenario: Reading the operations guide
- **WHEN** an operator reads `docs/operations.md`'s optional features section
- **THEN** it says how to give one stack a feature without the others, and how to make the host require a profile
