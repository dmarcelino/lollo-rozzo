# mini-apps/isolation Specification

## Purpose

Keeps agent-written Mini Apps contained: they run on a host and under an Access audience of their own, in a sandboxed frame that reaches only its own app's data through our shell, and `lolloctl check` refuses a stack that loosens any of it.

## Requirements

### Requirement: Opt-in profile
Mini Apps SHALL run only in stacks whose profile list holds `lollo-mini-apps`. With the profile off, no `lollo-mini-apps` container, apps host route or Mini Apps MCP entry SHALL exist for the stack.

#### Scenario: Profile off
- **WHEN** a stack's profiles do not include `lollo-mini-apps`
- **THEN** no `lollo-mini-apps` container runs, the shared MCP list has no Mini Apps entry, and the apps host has no route

#### Scenario: Profile turned on
- **WHEN** an operator runs `lolloctl profiles alfred cloudflared,lollo-pipelock,lollo-mini-apps`
- **THEN** the stack gets the apps host `alfred-apps.example.com`, its Access application and route, the `lollo-mini-apps` service and its MCP entry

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

### Requirement: Each app runs in an opaque-origin sandbox
Every app document SHALL be served with a policy that sandboxes it without same-origin rights, so the browser gives it an opaque origin. The policy SHALL allow scripts, deny pop-ups, top-level navigation, modal dialogs and downloads, and allow framing only by the apps origin.

#### Scenario: App reads the shell
- **WHEN** an app's script reads `parent.document` or `document.cookie`
- **THEN** the browser refuses it, and the app gets no cookie and no part of the shell

#### Scenario: App opens a window or leaves the page
- **WHEN** an app's script calls `window.open` or sets `top.location`
- **THEN** the browser blocks it

#### Scenario: Another site frames an app
- **WHEN** a page on another origin frames an app document
- **THEN** the browser refuses to render it

### Requirement: An app has no network of its own
The app document's policy SHALL allow no connections (`fetch`, XHR, WebSocket, EventSource, beacons), no form submission, no `base` element, and scripts, styles and fonts only inline. Images SHALL be limited to `data:` and `blob:` URLs. The guide SHALL name the channels browsers leave outside any policy: WebRTC, and the frame navigating itself to another address.

#### Scenario: App calls an outside server
- **WHEN** an app's script calls `fetch("https://attacker.example.com/")`
- **THEN** the browser blocks the request

#### Scenario: App calls the service directly
- **WHEN** an app's script calls the service's JSON routes on the apps host
- **THEN** the browser blocks the request, and the service would refuse it anyway as not coming from the shell

#### Scenario: App navigates its own frame away
- **WHEN** an app's script sets its own `location` to another site
- **THEN** the shell closes the frame on its second load, says so, and answers no further call

#### Scenario: App loads a script from a CDN
- **WHEN** an app document has `<script src="https://cdn.example.com/lib.js">`
- **THEN** the browser does not load it

### Requirement: Libraries come inlined with the app
The service SHALL build each app document with the SDK and the libraries its version names (`preact`, `chart`) inlined, from copies pinned in the image by version and hash. A version SHALL name only libraries the service ships.

#### Scenario: App uses charts
- **WHEN** a version names the `chart` library
- **THEN** its document carries Chart.js inline, and the app draws a chart with no request for a script

#### Scenario: Unknown library
- **WHEN** an agent saves a version naming the library `jquery`
- **THEN** the save fails, naming the libraries that exist

### Requirement: App documents load only inside the shell
The service SHALL serve an app document only when the request is for a frame and comes from the apps origin. A top-level request for an app document SHALL get the app's shell page instead, never the document itself.

#### Scenario: Direct visit to an app document
- **WHEN** a person opens an app document's URL in the address bar
- **THEN** the service does not serve the document and points to the app's shell page

### Requirement: The shell is the app's only channel
The shell SHALL accept a message only from its own app frame, only for the SDK's fixed calls, and SHALL make each call to the service itself, with the signed-in person's rights. The service's JSON routes SHALL accept calls only from the shell's own script on the apps origin.

#### Scenario: Message from another window
- **WHEN** a window other than the shell's own app frame posts a storage call to the shell
- **THEN** the shell ignores it

#### Scenario: Unknown call
- **WHEN** the app frame posts a call the SDK does not define
- **THEN** the shell refuses it and makes no request

### Requirement: The shell labels what runs inside it
The shell SHALL always show, outside the app's frame, the app's name, that an agent made it, the version shown and, for the owner, whether that version is a draft not yet published. Agent-written text in the shell or the Mini Apps area SHALL be shown escaped and cleaned of invisible characters.

#### Scenario: Owner opens a draft
- **WHEN** the owner opens an app whose newest version is not published
- **THEN** the frame says "draft, not published" with the version number

#### Scenario: Name with hidden characters
- **WHEN** an agent names an app with Unicode tag characters or a right-to-left override
- **THEN** the shell and the Mini Apps area show the name without them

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

### Requirement: App documents reach the browser unaltered
The service SHALL serve every app document with an instruction to intermediaries not to transform it, so that an email address in an app's HTML reaches the browser as the agent wrote it, whatever the zone's Email Address Obfuscation setting. This SHALL hold for every version, whenever it was saved, and the document SHALL still never be stored by a cache.

#### Scenario: Address typed into an app
- **WHEN** a person opens an app whose HTML holds `<p>Questions: hal@example.com</p>`, on a zone with Email Address Obfuscation on
- **THEN** the app shows `hal@example.com`, not `[email protected]`

#### Scenario: App saved before this change
- **WHEN** a person opens an app whose last version was saved before the stack was updated
- **THEN** its addresses show as written, with no new version saved

#### Scenario: The document's headers
- **WHEN** the shell's frame loads an app document
- **THEN** its `Cache-Control` header holds both `no-store` and `no-transform`
