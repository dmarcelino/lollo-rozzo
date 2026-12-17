# mini-apps/versions Specification

## Purpose

Keeps every version of a Mini App, decides which version each person runs, changes stored data only through declared migration steps after a snapshot, and lets the owner go back to an earlier version without losing the way forward.

## Requirements

### Requirement: History only grows
Every save SHALL add a new numbered version. No version SHALL be changed or removed except when its app is deleted. Restoring SHALL add a new version too.

#### Scenario: Agent saves twice
- **WHEN** an agent saves an app's code twice
- **THEN** the app has two new versions, and both stay readable in its history

### Requirement: Private apps go live on save
While an app has no grants, a saved version SHALL become both the owner's version and the published version at once, and its migration steps SHALL run at once, after a snapshot.

#### Scenario: Owner iterating in chat
- **WHEN** an agent saves version 3 of an app nobody else can open
- **THEN** the owner sees version 3 on their next load, with no publish step

### Requirement: Shared apps wait for the owner to publish
Once an app has grants, a saved version SHALL become the owner's version only. Everyone else SHALL keep running the published version until an owner publishes the new one on the app's page.

#### Scenario: Draft of a shared app
- **WHEN** an agent saves version 8 of an app shared with `hal@example.com`, whose published version is 7
- **THEN** the owner sees version 8, labelled as a draft, and `hal@example.com` still gets version 7

#### Scenario: Owner publishes
- **WHEN** the owner publishes version 8
- **THEN** every person with access gets version 8 on their next load

### Requirement: Migration steps are a closed set of data
A version MAY carry an ordered list of migration steps, each one of `rename_collection`, `rename_field`, `set_default` (only where the field is missing), `map_values`, `drop_field` and `drop_collection`. The service SHALL refuse at save any other step, a malformed step, or more steps than its limit. Steps SHALL never carry code.

#### Scenario: Unknown step
- **WHEN** an agent saves a version with a step `run_script`
- **THEN** the save fails, naming the steps that exist, and no version is added

### Requirement: Steps run on all data after a snapshot
When a version with steps goes live, the service SHALL first snapshot the app's data, then apply the steps in order to `shared` and to every person's `mine`, all or nothing. A failure SHALL leave the data as it was and the previous version live.

#### Scenario: Rename a field
- **WHEN** a version that renames `products.price` to `cost` is published
- **THEN** a snapshot is kept, and every `products` record in `shared` and in each person's `mine` has `cost` instead of `price`

#### Scenario: A step fails
- **WHEN** a step fails part-way through publishing
- **THEN** no record has changed, the previous version stays published, and the owner sees why

### Requirement: The owner sees the steps before publishing
The publish page SHALL list a version's steps in plain words, naming each collection and field, before the Publish button.

#### Scenario: Publish page
- **WHEN** the owner opens the publish page of a version that drops `products.legacy_code`
- **THEN** the page says it removes `legacy_code` from every product, for everyone, before the button

### Requirement: A draft with steps runs on a preview copy
The owner SHALL see a draft that carries steps on a migrated copy of `shared` and of their own `mine`, which they may change, and which SHALL be thrown away when that draft is published or another version is saved. The frame SHALL say that changes made there will not be kept. A draft without steps SHALL run on the live data.

#### Scenario: Owner tries a draft with steps
- **WHEN** the owner adds an item while viewing a draft that renames a field
- **THEN** the item exists only in the preview copy, the frame says so, and the published data is unchanged

### Requirement: Restore keeps data when its shape is unchanged
An owner SHALL be able to restore any earlier version on the app's page. When no live version with steps lies between it and the published version, the restore SHALL add a new published version with that code and keep the data as it is.

#### Scenario: Undo a layout change
- **WHEN** the owner restores version 5, and versions 6 and 7 carried no steps
- **THEN** version 8 is published with version 5's code, and no data changes

### Requirement: Restore across a migration puts back the matching snapshot
When steps lie between the chosen version and the published one, the page SHALL say which date the data returns to and how many people's data changes. On confirmation the service SHALL snapshot today's data, put back the snapshot taken before the first of those steps, and publish the restored code. If that snapshot no longer exists, the restore SHALL be refused, saying why.

#### Scenario: Restore before a rename
- **WHEN** the owner restores version 4 and version 6 renamed a field
- **THEN** after the warning, today's data is kept as a snapshot, the data taken before version 6's steps is put back, and version 4's code is published as a new version

#### Scenario: Snapshot pruned
- **WHEN** the owner tries to restore a version whose matching snapshot was pruned
- **THEN** the page refuses the restore and says the snapshot is no longer kept

### Requirement: A limited number of snapshots
The service SHALL keep the most recent snapshots of each app, 10 by default, and remove older ones.

#### Scenario: Eleventh snapshot
- **WHEN** an app with 10 snapshots takes another
- **THEN** its oldest snapshot is removed
