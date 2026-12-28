# Spec Delta

## MODIFIED Requirements

### Requirement: Steps run on all data after a snapshot
When a version with steps goes live, the service SHALL first snapshot the app's data, then apply the steps in order to `shared`, to every person's `mine` and to every person's `each`, all or nothing. A failure SHALL leave the data as it was and the previous version live.

#### Scenario: Rename a field
- **WHEN** a version that renames `products.price` to `cost` is published
- **THEN** a snapshot is kept, and every `products` record in `shared`, in each person's `mine` and in each person's `each` has `cost` instead of `price`

#### Scenario: A step fails
- **WHEN** a step fails part-way through publishing
- **THEN** no record has changed, the previous version stays published, and the owner sees why

#### Scenario: Authors survive a migration
- **WHEN** a version that renames collection `answers` to `rsvps` is published
- **THEN** every `each` record keeps its author, and each person's record is under `rsvps` as theirs

### Requirement: A draft with steps runs on a preview copy
The owner SHALL see a draft that carries steps on a migrated copy of `shared`, of every person's `each` and of their own `mine`, which they may change, and which SHALL be thrown away when that draft is published or another version is saved. The frame SHALL say that changes made there will not be kept. A draft without steps SHALL run on the live data.

#### Scenario: Owner tries a draft with steps
- **WHEN** the owner adds an item while viewing a draft that renames a field
- **THEN** the item exists only in the preview copy, the frame says so, and the published data is unchanged

#### Scenario: Owner previews a poll's migration
- **WHEN** the owner opens a draft with steps of an app where three friends answered in `each`
- **THEN** the draft lists the three answers, migrated, and the owner's own answer there is kept only in the preview copy
