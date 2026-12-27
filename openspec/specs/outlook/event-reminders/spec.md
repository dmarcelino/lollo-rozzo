# outlook/event-reminders Specification

## Purpose

Lets agents see, set and turn off the reminder Outlook shows the person before a calendar event, within the calendar level the person chose.

## Requirements

### Requirement: Events show their reminder
`list_events` and `read_event` SHALL give each event's reminder as `reminderMinutes`: the minutes before the event's start at which Outlook reminds the person, or `null` when the reminder is off.

#### Scenario: A reminder that is on
- **WHEN** an agent lists or reads an event whose reminder is on, 15 minutes before
- **THEN** the event has `reminderMinutes` 15

#### Scenario: A reminder that is off
- **WHEN** an agent reads an event whose reminder is off, and Outlook still holds 15 minutes for it
- **THEN** the event has `reminderMinutes` `null`

#### Scenario: A reminder at the start
- **WHEN** an agent reads an event whose reminder is on, 0 minutes before
- **THEN** the event has `reminderMinutes` 0, not `null`

### Requirement: An event without its text shows no reminder
An event that screening withholds, or has not judged yet, SHALL be answered without `reminderMinutes`.

#### Scenario: A withheld invitation
- **WHEN** screening is on and an agent lists a window that holds a stranger's flagged invitation
- **THEN** that event is withheld as before, and its answer has no `reminderMinutes`

### Requirement: An event can be created with a reminder
`create_event` SHALL take an optional `reminder`: a number of minutes, which turns the reminder on that long before the start, or `"off"`, which creates the event without one. With none given, the request to Outlook SHALL say nothing about a reminder.

#### Scenario: With minutes
- **WHEN** an agent creates an event with `reminder` 30
- **THEN** the event is created with its reminder on, 30 minutes before

#### Scenario: Off
- **WHEN** an agent creates an event with `reminder` "off"
- **THEN** the event is created with its reminder off

#### Scenario: Not given
- **WHEN** an agent creates an event without `reminder`
- **THEN** Outlook is asked for the event with no reminder field, and applies its own default

### Requirement: An event's reminder can be changed
`update_event` SHALL take the same optional `reminder`, alone or with other fields. With none given, the event's reminder SHALL stay as it is.

#### Scenario: Only the reminder
- **WHEN** an agent updates an event with only `reminder` 60
- **THEN** the reminder is on, 60 minutes before, and Outlook is asked to change nothing else

#### Scenario: Turning it off
- **WHEN** an agent updates an event with `reminder` "off"
- **THEN** the event's reminder is off

#### Scenario: Not given
- **WHEN** an agent moves an event to another time without `reminder`
- **THEN** the request to Outlook says nothing about the reminder

### Requirement: A reminder that can't be used is refused
`create_event` and `update_event` SHALL accept as `reminder` only a whole number from 0 to 40320, or `"off"`. Any other value SHALL be refused without asking Outlook, with an answer that names `reminder` and says what is expected. An empty `reminder` SHALL count as not given.

#### Scenario: Out of range
- **WHEN** an agent creates an event with `reminder` -10 or 50000
- **THEN** the answer is an error that says `reminder` must be 0 to 40320 minutes or "off", and no request reaches Outlook

#### Scenario: Not minutes
- **WHEN** an agent updates an event with `reminder` "tomorrow"
- **THEN** the answer is the same error, and no request reaches Outlook

#### Scenario: Another field is valid
- **WHEN** an agent updates an event with a new subject and `reminder` 50000
- **THEN** the call is refused and the subject is not changed

### Requirement: Reminders follow the calendar levels
Seeing a reminder SHALL need calendar at `readonly`. Setting, changing or turning one off SHALL need `self-events` for an event without attendees and `full` for one with attendees, even when nothing else changes.

#### Scenario: The person's own event
- **WHEN** calendar is at `self-events` and an agent sets the reminder of an event without attendees
- **THEN** the reminder is set

#### Scenario: A meeting at self-events
- **WHEN** calendar is at `self-events` and an agent changes only the reminder of an event with attendees
- **THEN** the event is not changed and the answer says it needs calendar at `full`

#### Scenario: Read only
- **WHEN** calendar is at `readonly` and an agent sets a reminder
- **THEN** the tool is refused

### Requirement: The tools say what a reminder change does not promise
The descriptions of `create_event` and `update_event` SHALL say which values `reminder` takes. `update_event`'s SHALL also say that on a repeating event only the occurrence named changes, and that changing a meeting the person organises may send its attendees an update.

#### Scenario: An agent reads the tools
- **WHEN** an agent lists the Outlook tools
- **THEN** `update_event`'s description says a reminder set on one occurrence is not set on the series, and that attendees may be told of a change to a meeting the person organises
