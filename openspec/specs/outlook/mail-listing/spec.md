# outlook/mail-listing Specification

## Purpose

Lets agents list the mail in a folder of the connected mailbox, or of a listed shared mailbox, newest first, within a received-date range, and tells them when there is more to list.

## Requirements

### Requirement: A list is newest first and up to a limit of at most 100
`list_messages` SHALL return the messages of one folder (the inbox when none is named), newest received first, at most `limit` of them. A limit above 100 SHALL be taken as 100 and one below 1 as 1. With no limit given, it SHALL return up to 20. The cap of 100 SHALL also hold for `search_messages`, `list_events` and `list_tasks`.

#### Scenario: A limit above the cap
- **WHEN** an agent lists the inbox with a limit of 500 and the inbox holds 300 messages
- **THEN** it gets the newest 100

#### Scenario: Another tool's cap
- **WHEN** an agent lists events with a limit of 150 and the window holds 120 events
- **THEN** it gets 100 events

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
