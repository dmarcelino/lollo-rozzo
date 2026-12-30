# outlook/teams-connection Specification

## Purpose

Lets the person connect their Teams chats to the stack with the Microsoft sign-in the Outlook page already keeps, for reading and, only if they choose it, for agents to write to them alone, keep any chat private, and allow single chats with people from outside, while a problem with Teams never costs them their mail.

## Requirements

### Requirement: Teams is off until the person connects it
Teams SHALL be a service on the Outlook page and SHALL be off until the person connects it. While it is off, the sidecar SHALL ask Microsoft for no chat, keep no Microsoft Graph token for Teams and refuse every Teams tool. The one token both share MAY then be kept for Planner alone, while Planner is connected. No tool SHALL connect it or change its settings.

#### Scenario: After the upgrade
- **WHEN** a stack with a connected mailbox is upgraded to the version with Teams
- **THEN** Teams is off, the mailbox stays connected, and the person's other levels are as they were

#### Scenario: Saving the other levels
- **WHEN** agents may read chats and the person saves the mail level on the page
- **THEN** Teams stays as it was, with the same private and allowed chats

#### Scenario: Off while Planner is connected
- **WHEN** Teams is off, Planner is connected, and an agent calls a Teams tool
- **THEN** the tool is refused, though a Graph token is kept for Planner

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
When Microsoft gives no token that can read chats, Teams SHALL stay not connected and the page SHALL say so. The sidecar SHALL NOT ask Microsoft for that permission, nor keep the token it got, unless Planner is connected and the token opens Planner.

#### Scenario: The permission is missing
- **WHEN** Planner is off and the token Outlook's page uses for Graph does not hold a permission to read chats
- **THEN** nothing is stored, the page says that this account gives no access to chats, and mail works

#### Scenario: The token opens Planner only
- **WHEN** Planner is connected, the person connects Teams, and the token can't read chats
- **THEN** Teams stays not connected and the page says so, and Planner goes on with that token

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
Turning Teams off SHALL end a Teams renewal under way and every cursor, leaving the other services connected. It SHALL delete the Graph token from memory and from the volume, unless Planner is connected and can use it. The lists of private and of allowed chats SHALL stay for the next time. Disconnecting on the page SHALL always delete the token.

#### Scenario: Teams is turned off
- **WHEN** Planner is off and the person turns Teams off
- **THEN** the volume holds no Graph token, the Teams tools are refused, and mail works

#### Scenario: Turned on again
- **WHEN** the person connects Teams again with the same account
- **THEN** agents can read again, and the chats marked private or allowed earlier still are

#### Scenario: Teams is turned off while Planner is connected
- **WHEN** Planner is connected with the same token and the person turns Teams off
- **THEN** the Teams tools are refused, and Planner goes on without a new sign-in

### Requirement: The sign-in browser reaches Graph only for Teams or Planner
While Teams or Planner is connected or connecting, the sign-in browser's proxy SHALL also allow Microsoft Graph's host, by its exact name. It SHALL NOT allow it while both are off, and SHALL allow no host of Teams or Planner itself for this.

#### Scenario: Both are off
- **WHEN** Teams and Planner are off and a page in the sign-in browser calls `graph.microsoft.com`
- **THEN** the proxy refuses it

### Requirement: The guide says what Teams access is
The user guide SHALL say that the levels are the sidecar's limit and not Microsoft's, that the kept token could do more than they allow, writing to other people included, that this way in uses no app approval and needs the agreement of whoever manages the account, and that Microsoft can end it without notice.

#### Scenario: A person reads the security model
- **WHEN** a person reads the Outlook guide's security model
- **THEN** it states each of those points in plain words

### Requirement: Teams has two levels
Teams' levels SHALL be, lowest first, `readonly` and `self-messages`, set on the Outlook page only. `readonly` SHALL allow reading the chats the person allows, and `self-messages` SHALL also allow writing to the person in their own chat. Neither SHALL allow writing to anyone else.

#### Scenario: The higher level reads too
- **WHEN** Teams is at `self-messages` and an agent reads a chat with a colleague
- **THEN** the chat is read as at `readonly`, with the same chats left out

#### Scenario: Back to reading
- **WHEN** the person sets Teams from `self-messages` to `readonly`
- **THEN** the next message to the person is refused, and agents can still read

### Requirement: Connecting gives readonly
Connecting Teams SHALL set `readonly`, also when it was at `self-messages` before it was turned off. An upgrade SHALL leave Teams as it was. Only the person's own choice of `self-messages` on the page SHALL give that level.

#### Scenario: After the upgrade
- **WHEN** a stack where agents may read chats is upgraded to the version with `self-messages`
- **THEN** Teams is at `readonly`, with the same private and allowed chats

#### Scenario: Turned off and on
- **WHEN** Teams was at `self-messages`, and the person turns it off and connects it again
- **THEN** Teams is at `readonly`, and the page offers `self-messages`

#### Scenario: Choosing chats
- **WHEN** Teams is at `self-messages` and the person saves their choice of chats
- **THEN** the level stays as it was

#### Scenario: A page left open from another mailbox
- **WHEN** another mailbox was connected since the page was opened, and the person saves `self-messages` on it
- **THEN** nothing is saved, and the page says why

#### Scenario: A page left open from before a change
- **WHEN** the level was changed since the page was opened, and the person saves the level on it
- **THEN** nothing is saved, and the page shows the level as it is now

### Requirement: The page says what self-messages adds
Beside the choice of `self-messages`, the page SHALL say that agents can then write in the person's own Teams chat and to nobody else, that Teams shows and keeps those messages as the person's own, that each starts with the name the agent gives itself, which nothing checks, and that agents can't read that chat.

#### Scenario: Before choosing
- **WHEN** Teams is connected at `readonly` and the person opens the Outlook page
- **THEN** each of those points is next to the choice

### Requirement: A sign-in that can't send says so
When the kept token can read chats but holds no permission to send messages, reading SHALL work, the page SHALL say that this account gives no access to write, and the tool SHALL say so without sending anything. The sidecar SHALL NOT ask Microsoft for that permission.

#### Scenario: A token that only reads
- **WHEN** Teams is at `self-messages`, the token holds `Chat.Read` alone, and an agent writes to the person
- **THEN** nothing is sent, no renewal runs for it, and the agent can still read chats
