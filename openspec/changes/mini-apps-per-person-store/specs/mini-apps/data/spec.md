# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: Two scopes of data`
- TO: `### Requirement: Scopes of data`

## MODIFIED Requirements

### Requirement: Scopes of data
An app SHALL store records in collections within one of three scopes: `shared`, one set for the whole app; `mine`, one set per signed-in person, private to them; and `each`, one set per signed-in person, readable by everyone who can open the app. The storage API SHALL take the scope by name and SHALL refuse any other name.

#### Scenario: Unknown scope
- **WHEN** an app calls `store("submissions").put(...)`
- **THEN** the call fails with an error naming the scopes that exist, and nothing is stored

#### Scenario: Three scopes, same id
- **WHEN** an app writes a record with collection `notes` and id `a` in `shared`, `mine` and `each`
- **THEN** they are three separate records, each read back from its own scope

### Requirement: Owner exports data
An owner SHALL be able to download, from the app's page, a JSON file with the app's `shared` records, every person's `each` records with their author, and the owner's own `mine`.

#### Scenario: Export
- **WHEN** the owner taps Export on an app's page
- **THEN** they get a JSON file of the `shared` records, every `each` record with its `by`, and their own `mine`

#### Scenario: Others' private data stays out
- **WHEN** the owner exports an app where `hal@example.com` has `mine` and `each` records
- **THEN** the export holds `hal@example.com`'s `each` records and none of their `mine`

## ADDED Requirements

### Requirement: Everyone reads every person's entries
`list` on `each` SHALL return every person's records in that collection, each with `by`, its author's email, to everyone who can open the app, viewers included. `get` on `each` SHALL return only the caller's own record.

#### Scenario: Two friends answer
- **WHEN** `alfred@gmail.com` and `hal@example.com` each `put` a record with id `me` in `each` collection `answers`
- **THEN** a `list` of `answers` by either of them, or by any viewer, returns both records, one with `by` `alfred@gmail.com` and one with `by` `hal@example.com`

#### Scenario: Get is always one's own
- **WHEN** `hal@example.com` calls `get("answers", "me")` on `each`
- **THEN** they get their own record, or `null`, never `alfred@gmail.com`'s

### Requirement: Only its author changes an entry
`put`, `add` and `delete` on `each` SHALL act only on the caller's own records, whatever their role. A call SHALL NOT be able to name another author. Viewers, editors and owners SHALL all be able to write their own `each` records.

#### Scenario: Viewer answers
- **WHEN** a viewer's app calls `put` on `each`
- **THEN** the record is stored as theirs

#### Scenario: App tries to write as someone else
- **WHEN** an app calls `put` on `each` with a value or an argument naming `by` `alfred@gmail.com`, signed in as `hal@example.com`
- **THEN** the record is stored as `hal@example.com`'s, and its `by` is `hal@example.com`

#### Scenario: Editor deletes another's entry
- **WHEN** an editor's app calls `delete` on `each` with the id of another person's record
- **THEN** only a record of the editor's own with that id, if any, is deleted, and the other person's stays

### Requirement: The author is the service's, never the app's
The `by` of an `each` record SHALL be the signed-in email that wrote it, set by the service, lower-cased. No value or argument from the app SHALL set or change it.

#### Scenario: By in the value
- **WHEN** an app stores `{"by": "someone@example.com"}` as the value of its own `each` record
- **THEN** `list` returns the value unchanged, and the record's own `by` is the writer's email

### Requirement: A limit per person
The service SHALL refuse a write that would take one person's `each` records in an app past a per-person limit (256 KiB by default), and one that would add an `each` record for a person who already has the most one person may have in an app (1,000 by default, in all collections together), with an error naming the limit, in addition to the app's data limit. A write that makes one of the person's records smaller, and a delete, SHALL stay possible past either limit.

#### Scenario: One person fills their share
- **WHEN** a viewer's write would take their `each` records past the per-person limit
- **THEN** the write fails with `limit` naming the per-person limit, and every other person can still write theirs

#### Scenario: One person adds too many entries
- **WHEN** a viewer with 1,000 `each` records in an app adds another, however small
- **THEN** the write fails with `limit` naming the most entries per person, the viewer can still change or delete the ones they have, and every other person can still write theirs

#### Scenario: A migration takes a person past the size limit
- **WHEN** a published step has taken a person's `each` records past the per-person size limit, and they save one of them shorter
- **THEN** the record is saved
