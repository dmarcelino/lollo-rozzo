# outlook/mail-listing Specification

## Purpose

Lets agents list the mail in a folder of the connected mailbox, or of a listed shared mailbox, newest first, within a received-date range, and tells them when there is more to list.

## Requirements

### Requirement: A list is newest first and up to a limit of at most 30
`list_messages` SHALL return the messages of one folder (the inbox when none is named), newest received first, at most `limit` of them. A limit above 30 SHALL be taken as 30 and one below 1 as 1. With no limit given, it SHALL return up to 20. The cap of 30 SHALL also hold for `search_messages` and `list_events`; `list_tasks` SHALL return at most 50.

#### Scenario: A limit above the cap
- **WHEN** an agent lists the inbox with a limit of 500 and the inbox holds 300 messages
- **THEN** it gets the newest 30

#### Scenario: Another tool's cap
- **WHEN** an agent lists events with a limit of 150 and the window holds 120 events
- **THEN** it gets 30 events

#### Scenario: The cap for tasks
- **WHEN** an agent lists tasks with a limit of 150 and the list holds 120 tasks
- **THEN** it gets 50 tasks

### Requirement: A list may be limited to a received-date range
`list_messages` SHALL take an optional `since` and an optional `before`, each an ISO 8601 date or date-time. It SHALL return only messages received at or after `since` and before `before`, newest first. Either may be given alone. A value with a UTC offset SHALL be read at that offset; one without, and a date alone (its midnight), SHALL be read as UTC.

#### Scenario: A month
- **WHEN** an agent lists the inbox with `since` 2026-12-01 and `before` 2027-01-01
- **THEN** it gets the newest messages received in December 2026 (UTC), up to its limit, and none from November or January

#### Scenario: Only before
- **WHEN** an agent lists the inbox with `before` 2026-12-23T00:00:00Z
- **THEN** it gets the newest messages received before that time

#### Scenario: A shared mailbox
- **WHEN** an agent lists a listed shared mailbox's inbox with `since` 2026-12-01
- **THEN** the range applies to that mailbox's messages, as to the person's own

#### Scenario: An offset
- **WHEN** an agent gives `since` 2026-12-01T00:00:00+01:00
- **THEN** messages received from 2026-11-30T23:00:00Z on are included

### Requirement: A range that can't be read is refused
`list_messages` SHALL refuse, without asking Outlook, a `since` or `before` that is not an ISO 8601 date or date-time, and a range whose `before` is not after its `since`. The answer SHALL say which value is wrong and what is expected.

#### Scenario: Not a date
- **WHEN** an agent lists the inbox with `since` "last week"
- **THEN** the answer is an error that says `since` must be an ISO 8601 date or date-time, and no request reaches Outlook

#### Scenario: An empty range
- **WHEN** an agent lists the inbox with `since` 2026-12-10 and `before` 2026-12-01
- **THEN** the answer is an error that says `before` must be after `since`, and no request reaches Outlook

### Requirement: A list says when there is more
`list_messages`' answer SHALL say, as `more`, whether the folder holds further messages in the range beyond those returned. It SHALL say `more` false when Outlook has no further page.

#### Scenario: More than the limit
- **WHEN** the inbox holds 30 messages in the range and an agent lists it with a limit of 20
- **THEN** it gets 20 messages and `more` is true

#### Scenario: All of them
- **WHEN** the inbox holds 12 messages in the range and an agent lists it with a limit of 20
- **THEN** it gets 12 messages and `more` is false

#### Scenario: Going further back
- **WHEN** an agent got `more` true and lists again with `before` set to the oldest returned message's received time
- **THEN** it gets the messages received before that one, newest first

### Requirement: The range changes nothing about screening or access
A list with a range SHALL be checked against the person's mail level, limited to listed shared mailboxes, and screened like any other list.

#### Scenario: Mail off
- **WHEN** mail is off and an agent lists the inbox with a range
- **THEN** the tool is refused, as without a range

#### Scenario: Screening on
- **WHEN** screening is on and an agent lists a range that holds a stranger's flagged email
- **THEN** that email is withheld, as in a list without a range

### Requirement: A list shows at most three recipients of an item
`list_messages` and `search_messages` SHALL return at most the first 3 of a message's `to` recipients, and `list_events` at most the first 3 of an event's attendees. When some are left out, the item SHALL say how many, as `moreRecipients` or `moreAttendees`; otherwise it SHALL hold neither. `read_message` and `read_event` SHALL return all of them.

#### Scenario: An email to many people
- **WHEN** an agent lists an inbox that holds an email sent to 200 people
- **THEN** that email shows 3 recipients and `moreRecipients` 197

#### Scenario: Three or fewer
- **WHEN** an agent lists an inbox that holds an email sent to 3 people
- **THEN** that email shows all 3 and has no `moreRecipients`

#### Scenario: A meeting with many attendees
- **WHEN** an agent lists a window that holds a meeting with 20 attendees
- **THEN** that meeting shows 3 attendees and `moreAttendees` 17

#### Scenario: Reading the message
- **WHEN** an agent reads the email sent to 200 people
- **THEN** it gets all 200 recipients

### Requirement: A full page reaches the agent whole
A tool's answer with as many items as its cap allows SHALL stay under the 30,000 characters that Lettuce passes on, for items with subjects of up to 80 characters, addresses of up to 30, full previews and many recipients, with screening on.

#### Scenario: A full page of long messages
- **WHEN** screening is on and an agent lists 30 messages, each with an 80-character subject, a preview at its full length and 20 recipients, and more follow
- **THEN** the answer is under 30,000 characters and holds all 30 messages, `more` and the `cursor`

#### Scenario: A full window of large meetings
- **WHEN** an agent lists 30 events with 20 attendees each
- **THEN** the answer is under 30,000 characters and holds all 30 events
