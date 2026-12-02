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

### Requirement: Telegram is refused while it cannot use the proxy
`lolloctl profiles` and `up` SHALL refuse a profile list holding both `telegram` and `lollo-pipelock`, before writing anything, saying that the Telegram channel cannot reach Telegram through pipelock yet and pointing to the tracking issue.

#### Scenario: Both profiles asked for
- **WHEN** an operator runs `lolloctl profiles cloudflared,telegram,lollo-pipelock`
- **THEN** the command fails before writing any list, naming the conflict and the issue

#### Scenario: Existing stack with both
- **WHEN** an upgraded stack's list holds both profiles and the operator runs `lolloctl up <name>`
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
