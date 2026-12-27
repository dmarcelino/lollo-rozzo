# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: A list is newest first and up to a limit of at most 100`
- TO: `### Requirement: A list is newest first and up to a limit of at most 30`

## MODIFIED Requirements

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

## ADDED Requirements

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
