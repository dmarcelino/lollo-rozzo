# Spec Delta

## MODIFIED Requirements

### Requirement: Roles decide what a person may do
A viewer SHALL read the app's `shared` data and every person's `each` records, and read and write their own `mine` and their own `each`. An editor SHALL also write `shared`. Only an owner SHALL change grants, publish, restore, delete the app, remove a person's `each` records or export its data. No role SHALL change the app's code from the apps host.

#### Scenario: Viewer writes shared data
- **WHEN** a viewer's app calls `put` on the `shared` scope
- **THEN** the service refuses it and nothing is stored

#### Scenario: Viewer answers a poll
- **WHEN** a viewer's app calls `put` on the `each` scope
- **THEN** the record is stored as the viewer's own, and every person who can open the app sees it in `list`

#### Scenario: Editor tries to share
- **WHEN** an editor posts the sharing form for an app
- **THEN** the service refuses it

### Requirement: Owner deletes an app
Only an owner SHALL delete an app, on its page on the lollo host, after a confirmation that says how many people have data in it. Deleting SHALL remove its versions, grants, requests, data (every person's `mine` and `each` included) and snapshots.

#### Scenario: Delete a shared app
- **WHEN** the owner deletes an app in which three people have personal data
- **THEN** the confirmation says so before the delete, and afterwards nothing of the app remains and its URL answers "no access"

## ADDED Requirements

### Requirement: Owner removes one person's entries
An owner SHALL be able to remove every `each` record of one person, on the app's page, through a form protected against cross-site requests, after a confirmation that names the person and how many records go. Revoking a person's grant SHALL keep their `each` records. No MCP tool SHALL remove entries.

#### Scenario: Spam from a stranger
- **WHEN** the owner removes the entries of `hal@example.com`, whom they approved by mistake
- **THEN** after the confirmation, none of `hal@example.com`'s `each` records remain, and everyone else's are untouched

#### Scenario: Revoked person's answers stay
- **WHEN** the owner revokes `hal@example.com`'s grant on an app where they answered a poll
- **THEN** their `each` records stay visible to the others until the owner removes them

### Requirement: The page says entries show their author
The app's sharing section SHALL say that anyone the app is shared with may see the email of every person who writes to it.

#### Scenario: Owner shares a poll
- **WHEN** the owner opens the sharing section of an app
- **THEN** it says that people the app is shared with may see each other's email addresses
