# Spec Delta

## ADDED Requirements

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

## MODIFIED Requirements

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

### Requirement: lolloctl check holds both layers
With the `lollo-browser` profile, `lolloctl check` SHALL refuse a stack whose `lollo-browser-pipelock` or `lollo-browser-engine` would start without the stack's own Lettuce host, its lollo host and its Access team domain in their deny list.

#### Scenario: Deny list removed by an overlay
- **WHEN** an overlay sets the engine's or the browser pipelock's deny list to an empty value
- **THEN** `lolloctl check` refuses the stack, naming the missing hosts
