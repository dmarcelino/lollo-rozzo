# outlook/permission-levels Specification

## Purpose

Lets the person decide, per Outlook service, how far agents may go with the connected mailbox, ordered so that each level adds risk the person can see coming, and checked in the sidecar whenever a tool runs.

## Requirements

### Requirement: Levels are set per service on the Outlook page and checked when a tool runs
The person SHALL set mail, calendar, tasks, SharePoint, Teams and Planner each to off or one of that service's levels, on the Outlook page only. The sidecar SHALL check the level each time a tool runs, and SHALL refuse a tool the level does not allow, with an answer that names the level the tool needs and says the person can raise it on the Outlook page. No tool SHALL show or change a level.

#### Scenario: A tool above the level
- **WHEN** mail is at `readonly` and an agent calls a tool that writes a draft
- **THEN** the tool does nothing and the answer says it needs mail at `drafts`, which the person can set on the Outlook page

#### Scenario: A service that is off
- **WHEN** mail is off and an agent calls a mail tool that only reads
- **THEN** the tool is refused

#### Scenario: SharePoint is off
- **WHEN** SharePoint is off and an agent calls a SharePoint tool
- **THEN** the tool is refused and nothing is sent to SharePoint

#### Scenario: Planner is off
- **WHEN** Planner is off, Teams is on, and an agent calls a Planner tool
- **THEN** the tool is refused and Microsoft is asked for nothing of Planner

### Requirement: Levels are cumulative
Each level SHALL allow everything the levels below it in the same service allow.

#### Scenario: A higher level runs a lower level's tool
- **WHEN** mail is at `send` and an agent reads a message, writes a draft and moves a message
- **THEN** all three run

### Requirement: Mail's levels put drafts before organize
Mail's levels SHALL be, lowest first, `readonly`, `drafts`, `organize`, `send` and `full`, and the Outlook page SHALL list them in that order.

#### Scenario: The page's order
- **WHEN** the person opens the mail level's choices on the Outlook page
- **THEN** they read off, readonly, drafts, organize, send, full, in that order

### Requirement: What each mail level adds
Each mail level SHALL add, to the levels below it:
- `readonly`: reading folders, mail and attachments, in the own mailbox and in listed shared mailboxes.
- `drafts`: writing a new, reply or forward draft in the own mailbox.
- `organize`: moving, marking read or unread, flagging and categorising messages in the own mailbox.
- `send`: sending a draft.
- `full`: nothing more, today.

#### Scenario: Drafts without organizing
- **WHEN** mail is at `drafts` and an agent writes a reply draft, then tries to move the original message to another folder
- **THEN** the draft is written and the move is refused, with the answer saying it needs mail at `organize`

#### Scenario: Organize includes drafts
- **WHEN** mail is at `organize` and an agent writes a forward draft and flags a message
- **THEN** both run

#### Scenario: Organize does not send
- **WHEN** mail is at `organize` and an agent sends a draft
- **THEN** the send is refused, with the answer saying it needs mail at `send`
