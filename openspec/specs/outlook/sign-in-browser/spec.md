# outlook/sign-in-browser Specification

## Purpose

Runs the browser the person signs in to Microsoft with, and the sidecar renews the token with, so that it holds nothing at rest, runs only while needed, reaches only Microsoft, and is seen and used only through the person's Outlook page.

## Requirements

### Requirement: The browser's sandbox is always on
The sign-in browser SHALL run with Chromium's sandbox on, without capabilities and with no-new-privileges. It SHALL refuse to start Chromium with anything that turns the sandbox off, and a host where the sandbox fails SHALL run no sign-in browser.

#### Scenario: A flag that turns the sandbox off
- **WHEN** the sign-in browser's container is given `--no-sandbox` in its command or its environment
- **THEN** it refuses to start, and no Chromium runs

#### Scenario: A host without user namespaces
- **WHEN** Chromium's sandbox can't be set up on the host
- **THEN** the sign-in fails with a message that names the sandbox, and nothing retries without it

### Requirement: The browser runs only while it is needed
Chromium SHALL start only for a sign-in or a renewal that `lollo-outlook` asked for, and SHALL stop, with its profile deleted, when that ends. While no sign-in or renewal runs, the container SHALL run no Chromium. One sign-in or renewal SHALL run at a time.

#### Scenario: After a renewal
- **WHEN** a renewal has taken a new token
- **THEN** Chromium exits and its profile directory no longer exists

#### Scenario: A renewal during a sign-in
- **WHEN** a tool call needs a renewal while the person is signing in
- **THEN** the renewal does not start, and the tool says the person is signing in and to try again shortly

### Requirement: Nothing at rest in the browser
The sign-in browser's container SHALL mount no volume or host path, keep a read-only root, and write only to memory. It SHALL hold no secret but its own control secret. Cookies SHALL reach it from `lollo-outlook` for a renewal and leave with the browser.

#### Scenario: A restart
- **WHEN** the sign-in browser's container restarts
- **THEN** it holds no cookie, token, profile or page from before

### Requirement: Only lollo-outlook controls the browser
The sign-in browser SHALL accept control only from a connection that presents the stack's sign-in secret, which only it and `lollo-outlook` get, and SHALL never log that secret. It SHALL take no launch option from its client.

#### Scenario: A wrong secret
- **WHEN** a connection to the sign-in browser's control port presents another secret
- **THEN** it is refused and no Chromium starts

### Requirement: The browser reaches only Microsoft
The sign-in browser SHALL be on one internal network, shared only with `lollo-outlook`. Every request SHALL go through `lollo-outlook`'s proxy, which SHALL allow only HTTPS to Microsoft's sign-in and Outlook hosts, hosts the person allowed and, by exact name, Microsoft Graph's host while Teams or Planner is connected or connecting and the person's two SharePoint hosts while SharePoint is on. It SHALL refuse private, loopback, link-local and metadata addresses after resolving the name itself.

#### Scenario: A tracking image in a mail
- **WHEN** a page in the sign-in browser loads an image from a host that is neither Microsoft's nor allowed
- **THEN** the proxy refuses it

#### Scenario: Microsoft Graph while Teams or Planner is connected
- **WHEN** Teams or Planner is connected and a page in the sign-in browser calls `graph.microsoft.com`, then a name under it
- **THEN** the proxy lets the first through and refuses the second

#### Scenario: A name that resolves to a private address
- **WHEN** an allowed name resolves to a private or loopback address
- **THEN** the proxy refuses the connection

#### Scenario: SharePoint while it is on
- **WHEN** SharePoint is on for `example.sharepoint.com` and a page in the sign-in browser opens that host, then `other.sharepoint.com`
- **THEN** the proxy lets the first through and refuses the second

### Requirement: The person allows a company sign-in host
When the proxy refuses a host during a sign-in, the Outlook page SHALL show that host with a way to allow it, and an allowed host SHALL be listed with a way to remove it. Only the person on the page SHALL change that list; no MCP tool SHALL show or change it.

#### Scenario: A company that signs in with its own service
- **WHEN** a sign-in is redirected to `sso.example.com` and the proxy refuses it
- **THEN** the page lists `sso.example.com` as refused, the person allows it, and the next sign-in reaches it

### Requirement: The proxy serves only the sign-in browser
`lollo-outlook`'s proxy SHALL accept connections only from the sign-in browser's network, so no agent and no other service can use it as a way out.

#### Scenario: An agent tries the proxy
- **WHEN** a process in the app-server connects to the proxy's port on `lollo-outlook`
- **THEN** the connection is refused

### Requirement: The browser can't reach the sidecar's other routes
`lollo-outlook` SHALL refuse every request to its MCP endpoint and to its page that comes from the sign-in browser's network.

#### Scenario: A page calls the MCP endpoint
- **WHEN** a page loaded in the sign-in browser sends a request to `lollo-outlook`'s MCP endpoint
- **THEN** it is refused, at the proxy or at the endpoint

### Requirement: The stream is reachable only through the Outlook page
The person SHALL see and use the sign-in browser only through a connection from the Outlook page, which SHALL carry a valid lollo Access token, the page's own `Origin` and a single-use ticket the page fetched with its form token. Only one such connection SHALL be open at a time.

#### Scenario: Another site opens the stream
- **WHEN** a page on another site opens the stream's connection
- **THEN** it is refused

#### Scenario: Lettuce's Access token
- **WHEN** the connection carries an Access token for Lettuce's application, not the lollo's
- **THEN** it is refused

### Requirement: The stream shows where the person is
The Outlook page SHALL show, above the stream, the address of the page being streamed, as the browser reports it, so the person can check it before typing a password.

#### Scenario: A redirect to the company's sign-in
- **WHEN** the sign-in moves from `login.microsoftonline.com` to an allowed company host
- **THEN** the address above the stream changes to that host

### Requirement: The stream takes only pointer, keys and text
The stream SHALL pass to the browser only pointer, wheel, key and typed-text input and a viewport size, within fixed limits, and only while a sign-in is open. It SHALL refuse downloads, file pickers, new windows outside the stream and anything else, and SHALL never log what the person types.

#### Scenario: A keystroke after the sign-in ended
- **WHEN** the page sends a key after the sign-in has connected or been cancelled
- **THEN** the key reaches no browser

#### Scenario: A typed password in the logs
- **WHEN** the person types a known password through the stream
- **THEN** no log line of either container holds it

### Requirement: A renewal is never streamed
A renewal SHALL run with no stream open and SHALL take no input. If it needs the person, it SHALL stop.

#### Scenario: The person opens the page during a renewal
- **WHEN** a renewal is running and the person opens the Outlook page
- **THEN** the page shows no stream of it, and "Sign in" waits until the renewal has ended

### Requirement: lolloctl check holds the sign-in browser's isolation
With the `lollo-outlook` profile, `lolloctl check` SHALL refuse a stack where the sign-in browser loses its hardening, its sandbox profile, or its one network; where that network is not internal or has a member other than the browser and `lollo-outlook`; where it mounts anything; or where its control secret is missing or short.

#### Scenario: The browser gets the default network
- **WHEN** an overlay puts the sign-in browser on the stack's default network
- **THEN** `lolloctl check` fails and names the sign-in browser and its networks
