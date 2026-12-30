# Spec Delta

## ADDED Requirements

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

## MODIFIED Requirements

### Requirement: The guide says what Teams access is
The user guide SHALL say that the levels are the sidecar's limit and not Microsoft's, that the kept token could do more than they allow, writing to other people included, that this way in uses no app approval and needs the agreement of whoever manages the account, and that Microsoft can end it without notice.

#### Scenario: A person reads the security model
- **WHEN** a person reads the Outlook guide's security model
- **THEN** it states each of those points in plain words
