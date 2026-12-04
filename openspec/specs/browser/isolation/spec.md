# browser/isolation Specification

## Purpose

Keeps the agents' browser, which loads hostile pages and holds live sign-ins, contained: what it can run, what it can reach, where its data lives, and which checks refuse a stack that loosens any of it.

## Requirements

### Requirement: Opt-in profile that needs pipelock
The browser SHALL run only in stacks with the `lollo-browser` profile, and that profile SHALL require `lollo-pipelock`. `lolloctl profiles` and `up` SHALL refuse a profile list with `lollo-browser` but without `lollo-pipelock`, saying why.

#### Scenario: Browser without pipelock is refused
- **WHEN** an operator runs `lolloctl profiles cloudflared,lollo-browser`
- **THEN** the command fails before writing any list, naming `lollo-pipelock` as the missing dependency

#### Scenario: Profile off
- **WHEN** a stack's profiles do not include `lollo-browser`
- **THEN** no browser container runs and no `/browser/` route exists

### Requirement: Pages run apart from what controls them
Chromium and its display SHALL run in a container of their own, `lollo-browser-engine`, separate from `lollo-browser`, which holds the tools, the page, the settings, the audit log, the kept sign-ins and the token it sends notifications with. The engine SHALL mount no volume and hold none of that data at rest.

#### Scenario: What the engine holds
- **WHEN** the engine container is inspected
- **THEN** it has no named volume, no host path, no notification token, and no settings, audit log or saved sign-in on disk

### Requirement: Chromium's own sandbox stays on
Chromium SHALL run with its sandbox enabled, as a non-root user, and never with `--no-sandbox` or an equivalent switch. `lolloctl check` SHALL refuse a stack whose engine would start Chromium without the sandbox, and `up` SHALL refuse to start the browser on a host where the sandbox cannot work, rather than fall back.

#### Scenario: Sandbox switch added
- **WHEN** the rendered config or the engine's launch settings would pass `--no-sandbox` to Chromium
- **THEN** `lolloctl check` refuses the stack, citing the browser's rules

#### Scenario: Host without unprivileged user namespaces
- **WHEN** `up` runs on a host where Chromium's sandbox cannot start
- **THEN** the browser does not start and the operator is told which host setting to change, with a pointer to the guide

### Requirement: Hardened containers
Both browser services SHALL keep the sidecar hardening: read-only root, every capability dropped, `no-new-privileges`, no host path, no added capability, no shared namespace, no devices, no `volumes_from`, memory and process limits. The engine's seccomp profile SHALL be the browser's own, and `lolloctl check` SHALL refuse any other.

#### Scenario: Capability added back
- **WHEN** an overlay gives either browser service `cap_add: [SYS_ADMIN]`
- **THEN** `lolloctl check` refuses the stack

#### Scenario: Seccomp unconfined
- **WHEN** the engine's `security_opt` sets `seccomp=unconfined` or another profile
- **THEN** `lolloctl check` refuses the stack

### Requirement: The engine's only way out is pipelock
The engine SHALL be on one internal network of its own and no other, and that network SHALL hold only the engine, `lollo-browser` and `lollo-browser-pipelock`. Every request Chromium makes, loopback included, SHALL go through `lollo-browser-pipelock`, and Chromium SHALL not use QUIC, non-proxied WebRTC or DNS-over-HTTPS. The app-server and `lollo-pipelock` SHALL not join that network.

#### Scenario: Engine on the default network
- **WHEN** an overlay adds the stack's `default` network to the engine, or any other service to the engine's network
- **THEN** `lolloctl check` refuses the stack

#### Scenario: Page reaches a stack service
- **WHEN** a page's script requests `http://lollo-vault:8000/redeem`, the BFF, the app-server, `lollo-browser` or any private, loopback or link-local address
- **THEN** the request fails and no stack service receives it

#### Scenario: Page reaches the engine's own loopback
- **WHEN** a page's script requests any loopback port of the engine container
- **THEN** the request is refused by `lollo-browser-pipelock`

#### Scenario: Rebinding a public name to a private address
- **WHEN** a page's host name resolves to a public address and then to a private one
- **THEN** no request reaches the private address

#### Scenario: Ordinary browsing
- **WHEN** an agent opens a public HTTPS site
- **THEN** the page loads through `lollo-browser-pipelock`, which records a receipt

### Requirement: The engine obeys only lollo-browser
The engine's control and display connections SHALL listen only on its internal network and SHALL require a secret generated once per stack that only `lollo-browser` and the engine receive. `lollo-browser` SHALL refuse tool and page requests that arrive from the engine's network.

#### Scenario: Connection without the secret
- **WHEN** anything connects to the engine's control or display port without the stack's secret
- **THEN** the connection is refused

#### Scenario: Engine calls lollo-browser
- **WHEN** a request reaches `lollo-browser` from the engine's network
- **THEN** it is refused, whatever its path

### Requirement: Browser data stays on its own volume
The browser's stored state (kept sign-ins, settings, audit log) SHALL live only on the named volume `browser-data`, which only `lollo-browser` mounts, whatever the profiles. Nothing of it SHALL be written under `stacks/<name>/state/`. `lolloctl backup` SHALL NOT copy `browser-data`.

#### Scenario: Another service mounts the volume
- **WHEN** any service other than `lollo-browser` mounts `browser-data`, or a `volumes_from` names `lollo-browser`
- **THEN** `lolloctl check` refuses the stack, also when the `lollo-browser` profile is off

#### Scenario: Backup
- **WHEN** an operator runs `lolloctl backup <name>`
- **THEN** the backup contains no browser data, and the guide says sign-ins and settings must be made again after a restore

#### Scenario: Stack removed
- **WHEN** an operator runs `lolloctl remove <name>`
- **THEN** `browser-data` is deleted with the stack, and the confirmation says so when the volume exists

### Requirement: No Chromium profile, password store or extensions
Chromium SHALL run without a persistent profile directory, with its password manager, form autofill, payment-card storage and extensions turned off by policy, and SHALL open no remote-debugging port: it is driven over a pipe, and its launcher refuses any extra argument.

#### Scenario: Site offers to save a password
- **WHEN** an agent signs in to a site
- **THEN** Chromium offers to save nothing and stores no password or card

#### Scenario: Engine's listeners
- **WHEN** the engine is running
- **THEN** only its Playwright endpoint and its display port listen

### Requirement: The stack's own hosts are out of the engine's reach
`lollo-browser-pipelock` SHALL refuse every request to a denied host: the Lettuce host and the lollo host of every stack on this host, and the stack's Cloudflare Access team domain. It SHALL keep refusing its shipped blocklist too. The list SHALL come from `lolloctl`, never from `stack.env`.

#### Scenario: Agent opens the person's lollo host
- **WHEN** an agent opens `https://alfred-lollo.example.com/vault/` in a browser task
- **THEN** the request is refused by `lollo-browser-pipelock`, which signs a block receipt, and no request reaches Cloudflare

#### Scenario: Another stack's host
- **WHEN** a task of stack `alfred` opens the Lettuce host of stack `hal` on the same host
- **THEN** the request is refused

#### Scenario: Access sign-in page
- **WHEN** a task opens any URL on the stack's `<team>.cloudflareaccess.com`
- **THEN** the request is refused

#### Scenario: Indirect ways to the host
- **WHEN** a page reaches a denied host through a redirect chain, an iframe, a service worker's fetch, upper case, a trailing dot or a percent-encoded host
- **THEN** each request is refused

#### Scenario: Shipped blocklist kept
- **WHEN** a task opens a host on pipelock's shipped blocklist, such as a `pastebin.com` subdomain
- **THEN** the request is refused, as before this change

#### Scenario: Same domain, other host
- **WHEN** the stacks' hosts are under `example.com` and a task opens `https://www.example.com/`
- **THEN** the page loads through `lollo-browser-pipelock`

#### Scenario: A stack added later
- **WHEN** stack `hal` is added and stack `alfred` is next brought up
- **THEN** `alfred`'s browser pipelock refuses `hal`'s hosts too

### Requirement: Chromium blocks the denied hosts by policy
The engine SHALL start Chromium with a managed policy that blocks every denied host, besides the schemes it already blocks. The engine SHALL refuse to start when the deny list is missing or malformed, rather than start without the policy.

#### Scenario: Navigation to a denied host
- **WHEN** an agent navigates a task to the stack's lollo host
- **THEN** Chromium shows its "blocked by policy" page and sends no request

#### Scenario: Missing list
- **WHEN** the engine starts without a deny list, or with an entry that is not a host name
- **THEN** it exits with an error naming the variable and Chromium does not start

### Requirement: lolloctl check holds both layers
With the `lollo-browser` profile, `lolloctl check` SHALL refuse a stack whose `lollo-browser-pipelock` or `lollo-browser-engine` would start without the stack's own Lettuce host, its lollo host and its Access team domain in their deny list.

#### Scenario: Deny list removed by an overlay
- **WHEN** an overlay sets the engine's or the browser pipelock's deny list to an empty value
- **THEN** `lolloctl check` refuses the stack, naming the missing hosts

### Requirement: The browser's pipelock never reaches private destinations
`lollo-browser-pipelock` SHALL refuse every private, loopback and link-local destination, whatever the operator lists for agents in `PIPELOCK_DIRECT`, and SHALL refuse to start when given a list of private destinations to allow. `lolloctl check` SHALL refuse a stack that passes it such a list.

#### Scenario: LAN host listed for agents
- **WHEN** `PIPELOCK_DIRECT=192.168.1.0/24` and a page in a browser task requests `http://192.168.1.20/`
- **THEN** `lollo-browser-pipelock` refuses it with a block receipt

#### Scenario: Local model server
- **WHEN** a page requests `http://host.docker.internal:8000/`
- **THEN** the request is refused

#### Scenario: Allow-list passed by an overlay
- **WHEN** an overlay gives `lollo-browser-pipelock` a list of private destinations to allow
- **THEN** `lolloctl check` refuses the stack, and the service refuses to start if run anyway
