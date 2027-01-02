# outlook/connection Specification

## Purpose

Lets the person connect their Outlook mailbox to the stack by signing in on their own Outlook page, and keeps that connection working for agents without them, while the sign-in stays in the Outlook sidecar.

## Requirements

### Requirement: The person signs in on the Outlook page
The Outlook page SHALL let the signed-in person open a sign-in to Microsoft in a browser streamed to that page, and SHALL connect the mailbox once Outlook on the web has loaded in it. No other way of connecting SHALL exist: no bookmarklet, no pasted token, no MCP tool.

#### Scenario: A first sign-in
- **WHEN** the person presses "Sign in to Outlook", signs in to Microsoft in the stream and Outlook on the web loads
- **THEN** the stream closes, the page shows the account as connected, and agents' tools work within the policy

#### Scenario: An agent tries to connect
- **WHEN** an agent lists the Outlook tools and calls each of them
- **THEN** none starts a sign-in, connects an account or returns a token or a cookie

### Requirement: A sign-in that does not reach Outlook connects nothing
The sidecar SHALL connect an account only once it has taken a bearer token that Outlook on the web sent to Outlook's API. A sign-in closed, timed out or refused before that SHALL leave the previous state as it was and SHALL say why on the page.

#### Scenario: The person closes the sign-in
- **WHEN** the person presses "Cancel" before Outlook on the web has loaded
- **THEN** nothing is stored, the browser stops, and a mailbox connected before stays connected

#### Scenario: A sign-in left open
- **WHEN** a sign-in stays open for 10 minutes without reaching Outlook
- **THEN** it ends, nothing is stored, and the page says it timed out

### Requirement: The connection is kept sealed
The sidecar SHALL keep the token and the browser's Microsoft cookies only on its own volume, encrypted with the stack's Outlook key, which is not on that volume. It SHALL NOT write them unencrypted, log them, show them on the page or return them from any tool. `lolloctl backup` SHALL NOT copy them.

#### Scenario: The volume is copied
- **WHEN** someone copies the Outlook volume without the stack's environment
- **THEN** the copy holds no readable token, cookie or account address

#### Scenario: A canary in the logs
- **WHEN** a sign-in, a renewal and a tool call run with a known token and a known cookie value
- **THEN** no log line holds either value

### Requirement: Disconnecting deletes the sign-in
Disconnecting on the page SHALL delete the token and the cookies from memory and from the volume, stop any sign-in or renewal in progress, and leave agents' tools refusing with a "not connected" answer.

#### Scenario: Disconnect during a renewal
- **WHEN** the person disconnects while a renewal is running
- **THEN** the renewal ends, nothing it got is stored, and the volume holds no token or cookie

### Requirement: The token is renewed without the person
When a tool call needs the API and the token has less than five minutes left, the sidecar SHALL get a new token from the kept sign-in, without the person, before it calls the API. At most one renewal SHALL run at a time, and it SHALL end within the tool's time limit.

#### Scenario: A token near its end
- **WHEN** an agent reads a message four minutes before the token expires and the kept sign-in is still valid
- **THEN** the sidecar gets a new token, the message is read, and the new token and cookies are stored

#### Scenario: Two calls at once
- **WHEN** two tool calls find the token near its end at the same time
- **THEN** one renewal runs and both calls use its token

### Requirement: A failed renewal asks for a new sign-in
When a renewal cannot get a token, because Microsoft asks for a password, a second factor or a choice, or the browser can't reach it, the tool SHALL answer that Outlook is not connected and that the person can sign in again on the Outlook page. The page SHALL say the same. The sidecar SHALL NOT retry with the person's credentials or answer a prompt itself.

#### Scenario: Microsoft asks for the second factor again
- **WHEN** a renewal lands on Microsoft's sign-in page instead of Outlook
- **THEN** the renewal stops, the tool says to sign in again on the Outlook page, and the page shows "Sign in again"

### Requirement: The token goes only to Outlook
The sidecar SHALL send Outlook's token and Outlook's cookies only to Outlook's API host over HTTPS, directly, never through a proxy. It SHALL follow a next-page link only on that host, and refuse one elsewhere. One exception: for a search of Teams chats, while Teams is connected, it SHALL send the token, without the cookies, to Microsoft's search at one fixed address.

#### Scenario: A next-page link to another host
- **WHEN** a list answer's next-page link names another host
- **THEN** the sidecar refuses it, sends no request there, and the tool returns what it had with an error

#### Scenario: A search of Teams chats
- **WHEN** Teams is connected and an agent searches chats
- **THEN** Outlook's token goes to Microsoft's search at its one address, without the cookies, and the messages found are fetched from Microsoft Graph with Graph's own token, never Outlook's

#### Scenario: Teams is off
- **WHEN** Teams is off and agents use the mail, calendar and task tools
- **THEN** Outlook's token goes to Outlook's API host alone

#### Scenario: A SharePoint page
- **WHEN** SharePoint is on and an agent reads a SharePoint page
- **THEN** the request to SharePoint carries SharePoint's own cookies, and neither Outlook's token nor Outlook's cookies

### Requirement: A connection of an earlier version is not used
A session stored by an earlier version of the sidecar SHALL be treated as no connection. The policy, the screening switch and the trusted senders SHALL stay as they were.

#### Scenario: The first start after the upgrade
- **WHEN** the sidecar starts with a session sealed by the Graph version
- **THEN** the page says no account is connected and keeps the person's levels, recipients, shared mailboxes and screening settings

### Requirement: The guide says what the connection can do
The user guide SHALL say that the kept sign-in can sign in to other Microsoft 365 apps as the person, that sealing stops a copy of the volume but not someone holding both the volume and the stack's environment, that Outlook REST v2.0 is an API Microsoft announced it would retire, and that the tenant can refuse a sign-in from a server.

#### Scenario: A person reads the security model
- **WHEN** a person reads the Outlook guide's security model
- **THEN** it states each of those four points in plain words
