## MODIFIED Requirements

### Requirement: A host and audience of their own
Apps SHALL be served only on `<name>-apps.<domain>`, behind an Access application of its own whose audience is `CF_APPS_AUD`. The apps host SHALL route only to `lollo-mini-apps`. No app document, shell or app API SHALL be served on Lettuce's host or the lollo host. The lollo host SHALL route only `/mini-apps/` to `lollo-mini-apps`, for the owner's pages, which run no app code.

#### Scenario: Apps host routes
- **WHEN** the tunnel's routes for a stack with the profile are listed
- **THEN** every route on `alfred-apps.example.com` goes to `lollo-mini-apps`'s apps listener, the lollo host's `/mini-apps/` goes to its owner listener, and no route on Lettuce's host does

#### Scenario: Agents' endpoint not tunnelled
- **WHEN** someone requests `https://alfred-apps.example.com/mcp` or `/healthz`
- **THEN** the tunnel answers 404 and the request never reaches the service

#### Scenario: App document asked on the lollo host
- **WHEN** someone requests `https://alfred-lollo.example.com/mini-apps/a/<id>/doc`
- **THEN** no app document or shell is served

#### Scenario: Agent-written text on an owner page
- **WHEN** an app's name, a version's note or an agent's name holds HTML or script
- **THEN** the owner's pages on the lollo host show it as escaped text, under a policy that runs no script

### Requirement: The apps audience opens nothing else
`lollo-mini-apps` SHALL accept, on its apps listener, only tokens whose audience is `CF_APPS_AUD` and requests whose origin is the apps origin. On its owner listener it SHALL accept only tokens whose audience is `CF_LOLLO_AUD`, emails in `ALLOWED_USERS` and requests whose origin is the lollo origin. Every other lollo service SHALL refuse a token with the apps audience. `lolloctl check` SHALL refuse a stack where any other lollo service, or the owner listener, is configured with it.

#### Scenario: Apps token at the vault
- **WHEN** a person signed in to the apps host only sends that token to `/vault/` on the lollo host
- **THEN** the vault refuses it as an invalid sign-in

#### Scenario: Apps token at the owner pages
- **WHEN** a request to the owner listener carries a token whose audience is `CF_APPS_AUD`, even an owner's
- **THEN** it is refused as an invalid sign-in

#### Scenario: Lollo token at the apps service
- **WHEN** a request to the apps listener carries a token whose audience is `CF_LOLLO_AUD`
- **THEN** `lollo-mini-apps` refuses it as an invalid sign-in

#### Scenario: Misconfigured audience
- **WHEN** `lollo-news-radar`'s audience, or the owner listener's, is set to `CF_APPS_AUD`
- **THEN** `lolloctl check` refuses the stack, naming the service

### Requirement: Hardened service with no way out
`lollo-mini-apps` SHALL keep the lollo sidecar hardening (read-only root, every capability dropped, `no-new-privileges`, a memory cap), mount only `mini-apps-data`, and join only `default` and `agents`. Its only outbound request SHALL be to the notifications service's send API, with its own sender token. `lolloctl check` SHALL refuse a stack that departs from this.

#### Scenario: Extra mount
- **WHEN** an overlay mounts `vault-data` or a host path into `lollo-mini-apps`
- **THEN** `lolloctl check` refuses the stack

#### Scenario: Extra network
- **WHEN** an overlay adds `lollo-mini-apps` to the `browser` network
- **THEN** `lolloctl check` refuses the stack

#### Scenario: Proxy settings
- **WHEN** an overlay gives `lollo-mini-apps` an `HTTPS_PROXY`
- **THEN** `lolloctl check` refuses the stack
