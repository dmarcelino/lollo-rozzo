# mini-apps/data Specification

## Purpose

Defines the data a Mini App keeps between visits: the `shared` and `mine` scopes, records and their revisions, the limits, and how owners export it and the stack backs it up.

## Requirements

### Requirement: Two scopes of data
An app SHALL store records in collections within one of two scopes: `shared`, one set for the whole app, and `mine`, one set per signed-in person. The storage API SHALL take the scope by name and SHALL refuse any other name.

#### Scenario: Unknown scope
- **WHEN** an app calls `store("submissions").put(...)`
- **THEN** the call fails with an error naming the scopes that exist, and nothing is stored

### Requirement: Personal data is private to its person
A person's `mine` records SHALL be readable and writable only by that person, through the app. No owner page, export, MCP tool or other person SHALL read them.

#### Scenario: Owner looks for an invitee's data
- **WHEN** the owner exports an app's data
- **THEN** the export holds the `shared` records and the owner's own `mine`, and no other person's `mine`

#### Scenario: Two people's personal data
- **WHEN** `alfred@gmail.com` and `hal@example.com` each store `mine` records with the same collection and id
- **THEN** each reads back only their own record

### Requirement: Records carry a revision
Every record SHALL carry a revision that changes on every write. A write or delete that names a revision other than the current one SHALL fail with a conflict and return the current record.

#### Scenario: Two editors change the same item
- **WHEN** two editors read item 7 at revision 3, the first saves it, then the second saves it naming revision 3
- **THEN** the second write fails with a conflict and the current record, and the first editor's change stays

### Requirement: Data is read when the app opens and refreshed on focus
The shell SHALL give the app current data when it opens and SHALL tell the app when the tab regains focus so it can read again. There SHALL be no live push of other people's changes in this change.

#### Scenario: Back to the tab
- **WHEN** a person returns to an app's tab after another editor changed `shared` data
- **THEN** the app is told to refresh and reads the new data

### Requirement: Limits on data
The service SHALL refuse a write that would take an app past its data limit (20 MiB of records by default), and a record over the record size or nesting limits, with an error that names the limit. Reads SHALL keep working at the limit.

#### Scenario: App is full
- **WHEN** an editor's write would take the app's records past its limit
- **THEN** the write fails with an error naming the limit, and existing data stays readable

### Requirement: The agent never reads app data
No MCP tool or agent-facing route SHALL return records, record counts, collection names or any part of an app's stored data.

#### Scenario: Agent asks about the data
- **WHEN** an agent asks for the data of an app it built
- **THEN** no tool returns it, and the agent can only ask the person to describe it or to export and paste what they choose

### Requirement: Owner exports data
An owner SHALL be able to download an app's `shared` records and their own `mine` as JSON from the app's page.

#### Scenario: Export
- **WHEN** the owner taps Export on an app's page
- **THEN** they get a JSON file of the `shared` records and their own `mine`

### Requirement: Data is backed up with the stack
`lolloctl backup` SHALL copy `mini-apps-data` read-only, and `lolloctl restore` SHALL put it back, with apps, versions, grants, data and snapshots.

#### Scenario: Restore a stack
- **WHEN** an operator restores a stack from a backup taken with the profile on
- **THEN** its apps, versions, grants, data and snapshots are back as they were at the backup
