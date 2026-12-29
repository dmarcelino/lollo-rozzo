# stack/agent-egress Specification

## Purpose

States how traffic leaves a stack's agents: with the `lollo-pipelock` profile the agents' pipelock is the app-server namespace's only way out, every exit leaves a receipt, and the operator decides which private destinations agents may reach.

## Requirements

### Requirement: Pipelock is the agents' only way out
With the `lollo-pipelock` profile, every container in the app-server's network namespace SHALL reach destinations outside the stack only through `lollo-pipelock`. A process that ignores or unsets the proxy variables SHALL get no route out and no answer for an external name. Without the profile, the stack's networks SHALL stay as they are today.

#### Scenario: Proxy variable unset
- **WHEN** an agent runs `env -u HTTPS_PROXY -u https_proxy curl https://witness.example.com`
- **THEN** the connection fails and no packet reaches the witness

#### Scenario: Raw TCP and UDP
- **WHEN** an agent opens a TCP or UDP socket to a public address without the proxy
- **THEN** the connection fails

#### Scenario: DNS tunnel
- **WHEN** an agent resolves a name under a witness domain, directly or through the stack's resolver
- **THEN** it gets no answer, and no query reaches the witness domain's name server

#### Scenario: Ordinary proxied request
- **WHEN** an agent runs `curl https://example.com` with the proxy variables as set
- **THEN** the page loads through `lollo-pipelock`, which signs a receipt naming `example.com`

#### Scenario: Profile off
- **WHEN** a stack's profiles do not include `lollo-pipelock`
- **THEN** the app-server keeps the stack's `default` network and no container gets a proxy setting

### Requirement: Services agents call stay reachable without the proxy
With the `lollo-pipelock` profile, the app-server's namespace SHALL reach, without going through pipelock, every in-stack service agents, the BFF or the lollo executor call: the vault, Gmail triggers, News Radar, `lollo-browser`, `landing`, the search helpers, `google-mcp` and Gotenberg. `cloudflared` SHALL reach the BFF's port, and nothing else SHALL share that path.

#### Scenario: Vault redeem
- **WHEN** an agent runs `vault-run` with the profile on
- **THEN** the request reaches `lollo-vault` directly and pipelock records nothing of it

#### Scenario: Executor
- **WHEN** the lollo executor polls `landing`, `lollo-gmail-triggers` and `lollo-news-radar`
- **THEN** each request reaches its service directly, with its token never passing pipelock

#### Scenario: Person opens Lettuce
- **WHEN** the person opens the stack's Lettuce host
- **THEN** `cloudflared` reaches the BFF and the page loads

### Requirement: Every exit leaves a receipt
`lollo-pipelock` SHALL sign a receipt for every connection the app-server's namespace makes to a destination outside the stack, allowed or refused, naming the destination; a tunnel's receipt SHALL carry its byte count. `lolloctl receipts` SHALL verify and report this chain.

#### Scenario: Upload to an unknown host
- **WHEN** an agent sends a file to `https://attacker.example.com` through the proxy
- **THEN** the request is allowed and a signed receipt names `attacker.example.com` and the tunnel's byte count

#### Scenario: Refused destination
- **WHEN** an agent connects to a host on pipelock's blocklist or an unlisted private address
- **THEN** the connection is refused and a block receipt names it

### Requirement: The operator names the private destinations agents may reach
`lollo-pipelock` SHALL refuse private, loopback and link-local destinations, except the entries of `PIPELOCK_DIRECT` (`config.env` for every stack, then the stack's own) and `host.docker.internal`. An entry SHALL be a host name, a `.domain` suffix, an IP address or a CIDR range; `lolloctl` SHALL refuse anything else. A port in an entry SHALL be accepted and not enforced.

#### Scenario: Local model server
- **WHEN** an agent's model is served at `http://host.docker.internal:8000/v1` and `PIPELOCK_DIRECT` is empty
- **THEN** letta-code reaches it through `lollo-pipelock`

#### Scenario: Listed LAN range
- **WHEN** `PIPELOCK_DIRECT=192.168.1.0/24` and an agent connects to `192.168.1.20`
- **THEN** the connection is allowed and recorded

#### Scenario: Unlisted LAN address
- **WHEN** an agent connects to `10.0.0.1`, which no entry covers
- **THEN** `lollo-pipelock` refuses it with a block receipt

#### Scenario: Malformed entry
- **WHEN** `PIPELOCK_DIRECT` holds `*`, a URL or `10.0.0.0/33`
- **THEN** `lolloctl` refuses to run Compose for that stack, naming the entry

#### Scenario: Local model streams a reply about prompt injection
- **WHEN** a model server listed by name or address (or `host.docker.internal`) streams, over plain HTTP, a reply that quotes a prompt injection
- **THEN** the stream reaches letta-code whole, and pipelock still records the connection

#### Scenario: Entry with a port
- **WHEN** `PIPELOCK_DIRECT=nas.example.com:8443`
- **THEN** `nas.example.com` is allowed on any port, and the docs say ports are not enforced

### Requirement: SSH goes through the agents' pipelock
With the `lollo-pipelock` profile, every SSH connection started in the app-server, `git` over SSH included, SHALL travel through `lollo-pipelock` with no setting from the agent or the person; the configuration that does so SHALL come from `lolloctl`. A connection that skips it SHALL fail, since the network has no other way out.

#### Scenario: Git push over SSH
- **WHEN** an agent runs `git push` to a `git@github.com:` remote with a valid key
- **THEN** the push succeeds and a receipt names `github.com:22` with the tunnel's byte count

#### Scenario: SSH to a listed LAN machine
- **WHEN** `PIPELOCK_DIRECT` lists `build.example.com` and an agent runs `ssh build.example.com`
- **THEN** the session opens through `lollo-pipelock`

#### Scenario: SSH to an unlisted LAN machine
- **WHEN** an agent runs `ssh 10.0.0.5` and no entry covers it
- **THEN** ssh reports a proxy error 403 and no packet reaches `10.0.0.5`

#### Scenario: Proxy turned off by the agent
- **WHEN** an agent runs `ssh -o ProxyCommand=none git@github.com`
- **THEN** the connection fails

### Requirement: The namespace's other containers use the proxy
With the `lollo-pipelock` profile, the BFF and channel-gateway SHALL carry the same proxy settings as the app-server, so that their own outbound calls (Google, push services, model and image servers) go through `lollo-pipelock`.

#### Scenario: Push notification
- **WHEN** the BFF sends a web push notification to a device
- **THEN** it reaches the push service through `lollo-pipelock`

#### Scenario: Lettuce sign-in
- **WHEN** the person signs in to Lettuce through Cloudflare Access and the BFF fetches the Access team domain's keys to check the token
- **THEN** the request goes through `lollo-pipelock`, which does not refuse the Access team domain, and the sign-in succeeds

#### Scenario: Google connection
- **WHEN** the person connects Google in Settings
- **THEN** the BFF's calls to Google go through `lollo-pipelock` and the connection succeeds

### Requirement: News Radar fetches through the agents' pipelock
With the `lollo-pipelock` and `lollo-news-radar` profiles, every request News Radar's fetcher makes, robots.txt included, SHALL go through `lollo-pipelock`, keeping its own rules (confirmed sites, robots.txt, spacing, size caps, redirects by hand). Without `lollo-pipelock`, it SHALL keep connecting directly to public addresses only.

#### Scenario: Source fetched
- **WHEN** a confirmed monitor's source is fetched
- **THEN** pipelock records a receipt for its host, and the items arrive as before

#### Scenario: Source on a private address
- **WHEN** a source's host resolves to a private address
- **THEN** the fetch fails with a reason code and no request reaches that address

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

### Requirement: lolloctl check holds the egress topology
With the `lollo-pipelock` profile, `lolloctl check` SHALL refuse a stack where the app-server is on a non-internal network or misses either internal network, where a network the namespace uses is not internal, where a service other than the allowed ones joins those networks, or where the app-server, BFF or channel-gateway lacks the proxy settings, or the app-server or BFF the SSH configuration.

#### Scenario: App-server back on the default network
- **WHEN** an overlay adds `default` to the app-server
- **THEN** `lolloctl check` refuses the stack, naming the network

#### Scenario: Ingress network shared
- **WHEN** an overlay adds `lollo-vault` to the network between `cloudflared` and the app-server
- **THEN** `lolloctl check` refuses the stack

#### Scenario: BFF without the proxy
- **WHEN** an overlay removes `HTTPS_PROXY` from the BFF
- **THEN** `lolloctl check` refuses the stack

#### Scenario: SSH configuration removed or changed
- **WHEN** the app-server's or the BFF's SSH configuration is missing or routes anywhere but `lollo-pipelock`
- **THEN** `lolloctl check` refuses the stack

### Requirement: The agents' pipelock shares nothing with the browser's
`lollo-pipelock` SHALL never be on the browser's network, and no service SHALL share its network namespace. Its exceptions for private destinations SHALL never apply to the browser's engine.

#### Scenario: Agents' pipelock on the browser network
- **WHEN** an overlay adds `lollo-pipelock` to the browser's network
- **THEN** `lolloctl check` refuses the stack

### Requirement: status says when agents cannot leave the stack
`lolloctl status` SHALL report, for a stack with the `lollo-pipelock` profile, that agents leave only through pipelock, and SHALL warn when `lollo-pipelock` is not running, because nothing leaves the stack then, model calls included.

#### Scenario: Pipelock stopped
- **WHEN** `lollo-pipelock` is not running in a stack with the profile
- **THEN** `status` warns that agents cannot reach anything outside the stack, model providers included, and says how to start it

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

### Requirement: Existing installs keep their profile list
`lolloctl` SHALL NOT add `lollo-pipelock` to an install that already has a `config.env`, to its `REQUIRED_PROFILES`, nor to any stack's own list, on `init`, `up`, `apply` or `upgrade`. A list changes only through `lolloctl profiles`, `add --profiles`, or `apply` after an operator edited `stacks.conf` or `config.env`.

#### Scenario: Running init again
- **WHEN** `config.env` has `PROFILES=cloudflared,search` and the operator runs `lolloctl init`
- **THEN** `PROFILES` is unchanged, and no `REQUIRED_PROFILES` is written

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

#### Scenario: A stack that needs Slack or WhatsApp
- **WHEN** a stack's profiles are `cloudflared,slack,whatsapp,google` and the operator runs `lolloctl status`
- **THEN** the warning names both `slack` and `whatsapp` as profiles that cannot run beside pipelock yet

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
