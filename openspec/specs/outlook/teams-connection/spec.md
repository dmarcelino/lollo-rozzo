# outlook/teams-connection Specification

## Purpose

Lets the person connect their Teams chats to the stack with the Microsoft sign-in the Outlook page already keeps, for reading only, keep any chat private, and allow single chats with people from outside, while a problem with Teams never costs them their mail.

## Requirements

### Requirement: Teams is off until the person connects it
Teams SHALL be a service on the Outlook page and SHALL be off until the person connects it. While it is off, the sidecar SHALL ask Microsoft for no chat, keep no Teams token and refuse every Teams tool. No tool SHALL connect it or change its settings.

#### Scenario: After the upgrade
- **WHEN** a stack with a connected mailbox is upgraded to the version with Teams
- **THEN** Teams is off, the mailbox stays connected, and the person's other levels are as they were

#### Scenario: Saving the other levels
- **WHEN** agents may read chats and the person saves the mail level on the page
- **THEN** Teams stays as it was, with the same private and allowed chats

### Requirement: Connecting Teams lets agents read inside chats
When the person connects Teams, agents SHALL be able to read the chats of people inside the organization, new ones included, without another step. No chat of colleagues SHALL need the person's approval. The page SHALL list the person's chats, each with a way to keep it private, at any time after that.

#### Scenario: Connected
- **WHEN** the person connects Teams and does nothing else
- **THEN** agents can list, read and search the chats that hold only colleagues, and no chat with anyone from outside

#### Scenario: A page left open from another mailbox
- **WHEN** another mailbox was connected since the page was opened, and the person connects Teams on it
- **THEN** Teams is not connected, no agent can read, and the page says why

#### Scenario: One chat is kept private
- **WHEN** the person marks one chat as private
- **THEN** agents can read the other chats of colleagues, and not that one

#### Scenario: Connected before this rule
- **WHEN** a stack where Teams was connected, and agents had not been let in by the separate step an earlier build had, is upgraded
- **THEN** agents still can't read any chat, and the page says to turn Teams off and connect it again to let them

### Requirement: The person allows each chat with people from outside
A chat with anyone from outside the organization, or where that can't be told, SHALL be closed to agents until the person allows that one chat on the page. The page SHALL show why it is closed and, beside each such choice, that nothing checks what people from outside write there. The person SHALL be able to take the permission back at any time. The page SHALL offer no way to allow all of them at once, and no tool SHALL allow one.

#### Scenario: The person allows a customer's chat
- **WHEN** the person allows one of two chats that hold a customer
- **THEN** agents can list, read and search that one, and the other stays closed

#### Scenario: The permission is taken back
- **WHEN** the person takes the permission for a chat back
- **THEN** the next call for that chat is refused, one with an earlier cursor included

#### Scenario: An older page is saved
- **WHEN** the person takes a permission back, and then saves a page of the list that was open from before
- **THEN** nothing is saved, the permission stays taken back, and the page shows the choices as they are now

#### Scenario: Only colleagues are left in an allowed chat
- **WHEN** the last person from outside has left a chat the person had allowed
- **THEN** the page says that agents can read it, that the permission is now about people who join, and that keeping it private closes it

#### Scenario: Private and allowed
- **WHEN** a chat the person had allowed is marked private
- **THEN** agents can't read it, and its permission is gone when it is no longer private

### Requirement: The page says what agents will see
Next to the button that connects Teams, the page SHALL say that agents can then read all chats of people inside the organization, new chats included, except those kept private, that a chat with anyone from outside stays closed until the person allows it, that colleagues are not told, that nothing checks the text for instructions meant for agents, and that a company account needs the IT department's agreement.

#### Scenario: Before connecting
- **WHEN** the person opens the Outlook page with a mailbox connected and Teams off
- **THEN** the page states each of those points next to the button that connects Teams

### Requirement: Teams connects with the kept sign-in
When the person connects Teams with a mailbox connected, the sidecar SHALL first try the kept Microsoft sign-in, without the person. When Microsoft asks for the person, the page SHALL offer to sign in in the streamed browser. It SHALL register no app and ask for no permission beyond those Outlook's own page already has.

#### Scenario: The kept sign-in is enough
- **WHEN** the person connects Teams and Microsoft accepts the kept sign-in
- **THEN** Teams connects without a sign-in form

#### Scenario: Microsoft asks for the person
- **WHEN** the person connects Teams and Microsoft shows a sign-in form
- **THEN** the attempt stops, the page offers to sign in, and the mailbox stays connected

### Requirement: A sign-in without chat access says so
When Microsoft gives no token that can read chats, Teams SHALL stay not connected and the page SHALL say so. The sidecar SHALL NOT ask Microsoft for that permission, nor keep the token it got.

#### Scenario: The permission is missing
- **WHEN** the token Outlook's page uses for Graph does not hold a permission to read chats
- **THEN** nothing is stored, the page says that this account gives no access to chats, and mail works

### Requirement: Teams belongs to the connected account
The sidecar SHALL store a Teams token only when it names the account and tenant of the connected mailbox. What the person allowed SHALL hold for that account only: connecting another mailbox SHALL turn Teams off, delete its token and empty the lists of private and of allowed chats.

#### Scenario: Another account answers
- **WHEN** a Teams token names another account than the connected mailbox
- **THEN** it is not stored and the page says Teams came back as another account

#### Scenario: Another mailbox is connected
- **WHEN** agents may read the chats of `alfred@example.com` and the person connects `hal@example.com`
- **THEN** Teams is off and both lists are empty, and agents can read no chat until the person connects Teams for `hal@example.com`

### Requirement: The Teams token is kept sealed
The Teams token SHALL be kept only on the Outlook sidecar's own volume, encrypted with the stack's Outlook key and apart from the other sessions, and SHALL NOT be written unencrypted, logged, shown on the page or returned from a tool. `lolloctl backup` SHALL NOT copy it.

#### Scenario: Canaries of every session in the logs
- **WHEN** Outlook, SharePoint and Teams are connected with known secret values and each is renewed
- **THEN** no log line holds a value of any of them

### Requirement: Each token goes only where it belongs
The sidecar SHALL send the Teams token only to Microsoft Graph, directly and over HTTPS, and SHALL follow no redirect. If Microsoft's search is used, it SHALL send that service only the token Outlook's page itself uses for search, at one fixed address.

#### Scenario: An answer that redirects
- **WHEN** Graph answers a request with a redirect to any address
- **THEN** the sidecar does not follow it and sends no request there

#### Scenario: A next page at another host
- **WHEN** Graph's link to the next page names another host or another resource
- **THEN** the sidecar refuses it and sends no request there

### Requirement: Teams is renewed at the call that needs it
When a tool call finds the Teams token expired, the sidecar SHALL renew it from the kept sign-in, without the person, within the time a tool call has, and then make the call once more. It SHALL NOT renew in the background. A refusal for lack of access to a chat SHALL NOT start a renewal.

#### Scenario: An expired token
- **WHEN** an agent reads a chat, the Teams token has expired, and the kept sign-in is still valid
- **THEN** the token is renewed and the chat is read in the same call, or the answer says to try again in a minute

#### Scenario: No access to one chat
- **WHEN** Graph answers 403 for one chat and the token is valid
- **THEN** the tool says the chat can't be read, and no renewal runs

### Requirement: Teams and the other services fail apart
A renewal Microsoft refuses for Teams SHALL NOT mark Outlook or SharePoint as expired, nor the reverse. Waiting for a Teams token SHALL NOT make a mail tool's own renewal take longer. A call that can't wait for the sign-in browser SHALL say that it is busy.

#### Scenario: Teams gives no token
- **WHEN** a renewal gets Outlook's token and no Teams token
- **THEN** mail works, and the Teams tools say why chats can't be read

#### Scenario: Mail needs a renewal
- **WHEN** a mail tool finds Outlook's token expired while Teams is connected
- **THEN** the mail is read as soon as Outlook's token is there, without waiting for a Teams token

### Requirement: Turning off and disconnecting delete the token
Turning Teams off SHALL end a Teams renewal under way, delete its token from memory and from the volume, and end every cursor, leaving the other services connected. The lists of private and of allowed chats SHALL stay for the next time. Disconnecting on the page SHALL delete the token too.

#### Scenario: Teams is turned off
- **WHEN** the person turns Teams off
- **THEN** the volume holds no Teams token, the Teams tools are refused, and mail works

#### Scenario: Turned on again
- **WHEN** the person connects Teams again with the same account
- **THEN** agents can read again, and the chats marked private or allowed earlier still are

### Requirement: The sign-in browser reaches Graph only for Teams
While Teams is connected or connecting, the sign-in browser's proxy SHALL also allow Microsoft Graph's host, by its exact name. It SHALL NOT allow it while Teams is off, and SHALL allow no host of Teams itself for this.

#### Scenario: Teams is off
- **WHEN** Teams is off and a page in the sign-in browser calls `graph.microsoft.com`
- **THEN** the proxy refuses it

### Requirement: The guide says what Teams access is
The user guide SHALL say that read-only is the sidecar's limit and not Microsoft's, that the kept token could do more than read chats, that this way in uses no app approval and needs the IT department's agreement for a company account, and that Microsoft can end it without notice.

#### Scenario: A person reads the security model
- **WHEN** a person reads the Outlook guide's security model
- **THEN** it states each of those points in plain words
