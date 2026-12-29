## RENAMED Requirements

- FROM: `### Requirement: Telegram is refused while it cannot use the proxy`
- TO: `### Requirement: Messaging channels are refused while they cannot use the proxy`

## MODIFIED Requirements

### Requirement: Messaging channels are refused while they cannot use the proxy
`lolloctl profiles` and `up` SHALL refuse a profile list holding `lollo-pipelock` and any of `telegram`, `slack` and `whatsapp`, before writing anything, naming every such channel in the list, saying that a messaging channel cannot reach its service through pipelock yet and pointing to the tracking issue.

#### Scenario: Both profiles asked for
- **WHEN** an operator runs `lolloctl profiles cloudflared,telegram,lollo-pipelock`
- **THEN** the command fails before writing any list, naming the conflict and the issue

#### Scenario: Slack or WhatsApp asked for
- **WHEN** an operator runs `lolloctl profiles` with `slack` or `whatsapp` beside `lollo-pipelock`
- **THEN** the command fails before writing any list, naming that profile

#### Scenario: Several channels asked for
- **WHEN** an operator runs `lolloctl profiles cloudflared,telegram,whatsapp,lollo-pipelock`
- **THEN** the message names both `telegram` and `whatsapp`

#### Scenario: Existing stack with both
- **WHEN** an upgraded stack's list holds `lollo-pipelock` and a channel and the operator runs `lolloctl up <name>`
- **THEN** `up` stops before starting anything, with the same message

### Requirement: The default list is Lettuce's suggested list plus the vault and pipelock
The default profile list SHALL be `cloudflared,google,search,codex,claude,lollo-vault,lollo-pipelock`: the list upstream Lettuce suggests in its example environment file, plus `lollo-vault` and `lollo-pipelock`. Every other profile SHALL stay opt-in, and the text beside the default SHALL name `telegram`, `slack`, `whatsapp` and `pi` as profiles that cannot run with `lollo-pipelock` yet.

#### Scenario: The shipped default
- **WHEN** an operator reads the default list of a new install
- **THEN** it is `cloudflared,google,search,codex,claude,lollo-vault,lollo-pipelock`

#### Scenario: Extras stay opt-in
- **WHEN** a stack is created from the default list
- **THEN** it runs no Gmail triggers, News Radar, code editor, document tools or browser service

#### Scenario: Profiles that conflict are explained
- **WHEN** an operator reads the comment beside the default list
- **THEN** it names `telegram`, `slack`, `whatsapp` and `pi`, says they cannot run with `lollo-pipelock` yet, and says to drop `lollo-pipelock` to use them

### Requirement: The missing-pipelock warning only reports
The warning SHALL NOT change a command's exit status nor stop it, and SHALL NOT be a rule of `lolloctl check`: a stack without `lollo-pipelock` passes `check` and starts with `up` exactly as before.

#### Scenario: check still passes
- **WHEN** a correct stack with `lollo-vault` and no `lollo-pipelock` is checked
- **THEN** `lolloctl check <name>` exits 0 and reports the stack as ok, with the warning

#### Scenario: A stack that needs Telegram
- **WHEN** a stack's profiles are `cloudflared,telegram,google` and the operator runs `lolloctl up <name>`
- **THEN** the stack starts, and the warning says that Telegram cannot run beside pipelock yet

#### Scenario: A stack that needs Slack or WhatsApp
- **WHEN** a stack's profiles are `cloudflared,slack,whatsapp,google` and the operator runs `lolloctl status`
- **THEN** the warning names both `slack` and `whatsapp` as profiles that cannot run beside pipelock yet
