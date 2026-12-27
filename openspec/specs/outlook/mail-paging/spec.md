# outlook/mail-paging Specification

## Purpose

Lets agents go through a mail list or a mail search page by page, past what one call returns, with every page under the same access and screening rules as a first call.

## Requirements

### Requirement: An answer with more to come carries a cursor
The answers of `list_messages` and `search_messages` SHALL say, as `more`, whether Outlook has a further page. When `more` is true, the answer SHALL hold a `cursor` for that page. When `more` is false, it SHALL hold none.

#### Scenario: A search with more
- **WHEN** a search matches 30 messages and an agent searches with a limit of 20
- **THEN** it gets 20 messages, `more` true and a `cursor`

#### Scenario: Nothing more
- **WHEN** a search matches 12 messages and an agent searches with a limit of 20
- **THEN** it gets 12 messages, `more` false and no `cursor`

#### Scenario: A list with a range
- **WHEN** an agent lists the inbox with a `since`, and the range holds more messages than the limit
- **THEN** the answer holds `more` true and a `cursor`

### Requirement: A cursor returns the next page
Given a `cursor`, the tool that returned it SHALL return the page that follows, in the same order, from the same folder or query, date range and mailbox, with the page size of the first call. A cursor SHALL be usable again until it expires, and then ask for the same page.

#### Scenario: To the end of a list
- **WHEN** an inbox holds 70 messages that do not change, and an agent lists it with a limit of 30 and then follows each `cursor`
- **THEN** it gets pages of 30, 30 and 10, each message once, newest first, and the last page has `more` false

#### Scenario: Many messages in one second
- **WHEN** 50 messages were received in the same second and an agent goes through them with a limit of 30
- **THEN** the second page holds the other 20

#### Scenario: A shared mailbox
- **WHEN** an agent follows a cursor from a listed shared mailbox and gives only the `cursor`
- **THEN** the next page comes from that shared mailbox

#### Scenario: An answer that was lost
- **WHEN** an agent gives the same cursor twice within its lifetime
- **THEN** both calls ask Outlook for the same page

### Requirement: Paging ends
Following cursors SHALL come to an end even when Outlook links back to a page of the same list or search that was already followed. Such a link SHALL count as no further page.

#### Scenario: A link that goes back
- **WHEN** a page's link to the next page is one already followed on the way to it
- **THEN** the answer says `more` false and holds no `cursor`

### Requirement: A cursor continues only its own call
Beside a `cursor`, the call's other arguments SHALL be left out or have the first call's values. The tool SHALL refuse a different value, before asking Outlook, with an answer that names the argument. `search_messages` SHALL refuse a call with neither a query nor a cursor.

#### Scenario: Only the cursor
- **WHEN** an agent calls `search_messages` with only a `cursor`
- **THEN** it gets the next page of that search

#### Scenario: The same arguments repeated
- **WHEN** an agent repeats the first call's arguments and adds the `cursor`
- **THEN** it gets the next page

#### Scenario: Another range
- **WHEN** an agent gives a `cursor` with a `since` other than the first call's
- **THEN** the answer is an error that names `since`, and no request reaches Outlook

#### Scenario: Neither query nor cursor
- **WHEN** an agent calls `search_messages` with no query and no cursor
- **THEN** the answer is an error that asks for one of them, and no request reaches Outlook

### Requirement: A cursor that no longer holds is refused
A tool SHALL refuse a cursor it did not give, one older than an hour, and one from before the person disconnected or signed in again, screening was switched on or off, or the service restarted. The answer SHALL be the same in each case and tell the agent to start again without the cursor. No request SHALL reach Outlook.

#### Scenario: Made up
- **WHEN** an agent gives a `cursor` the service never returned
- **THEN** the answer is an error that says to start again without it

#### Scenario: The other tool's cursor
- **WHEN** an agent gives `list_messages` a cursor that `search_messages` returned
- **THEN** it is refused in the same way

#### Scenario: Another account
- **WHEN** the person signs in to Outlook as another account and an agent gives a cursor from before
- **THEN** it is refused, and nothing is read from either mailbox

#### Scenario: Screening switched on between pages
- **WHEN** an agent has a cursor from a list made with screening off, and the person switches screening on
- **THEN** the cursor is refused

### Requirement: Every page is checked like a first call
A call with a cursor SHALL be checked against the person's mail level and listed shared mailboxes as they are at that moment, and its messages SHALL be screened like those of any other list.

#### Scenario: Mail switched off between pages
- **WHEN** the person sets mail to off and an agent then gives a cursor
- **THEN** the tool is refused, as without a cursor

#### Scenario: A shared mailbox taken off the list
- **WHEN** the person removes a shared mailbox from the list and an agent gives a cursor from it
- **THEN** the tool is refused, as for any mailbox not listed

#### Scenario: A flagged email on a later page
- **WHEN** screening is on and a second page holds a stranger's flagged email
- **THEN** that email is withheld, as on a first page

### Requirement: Outlook's link stays inside the service
A tool's answer SHALL NOT hold Outlook's link to the next page or any part of it, and a cursor SHALL say nothing about the call it continues. The service SHALL NOT write a cursor's link to disk or to its logs.

#### Scenario: What an agent sees
- **WHEN** a search for words has more results
- **THEN** the `cursor` is a random id that holds neither the words, the mailbox nor a web address
