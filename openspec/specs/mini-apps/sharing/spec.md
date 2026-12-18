# mini-apps/sharing Specification

## Purpose

Decides who may reach a Mini App and what each person may do with it: the owner, editors and viewers by email, the Mini Apps area, and the actions only the owner may take on the page.

## Requirements

### Requirement: Anyone with a Google account may sign in to the apps host
The apps host's Access application SHALL admit any person who signs in with Google, and SHALL use a policy of its own, separate from the `ALLOWED_USERS` policy of Lettuce's host and the lollo host. `lolloctl users` SHALL NOT change the apps host's policy.

#### Scenario: Stranger signs in
- **WHEN** `hal@example.com`, who is not in the stack's `ALLOWED_USERS` and has no grant, signs in to the apps host
- **THEN** Access lets them through, and the service shows a "no access" page that names no app

#### Scenario: Other hosts stay closed
- **WHEN** `hal@example.com` opens Lettuce's host or the lollo host
- **THEN** Access refuses them as before

### Requirement: The stack's person owns every app
Every email in the stack's `ALLOWED_USERS` SHALL be an owner of every app in the stack, compared lower-cased. The service SHALL read the list as it stands at each request.

#### Scenario: Owner list changes
- **WHEN** an operator removes `alfred@gmail.com` from the stack with `lolloctl users`
- **THEN** that address no longer has owner rights on the apps host

### Requirement: Access is denied unless granted
The service SHALL refuse every app route to a signed-in person who is neither an owner nor holds a grant on that app. Grants SHALL be per app, per email (compared lower-cased and exact), with the role `viewer` or `editor`. An app with no grants SHALL be reachable by owners only.

#### Scenario: New app is private
- **WHEN** an agent creates an app and nobody has been granted access
- **THEN** only owners can open it, and every other signed-in person gets "no access"

#### Scenario: Grant for one app only
- **WHEN** `hal@example.com` is a viewer of app A
- **THEN** they can open app A, and every other app's routes refuse them without saying whether it exists

### Requirement: Roles decide what a person may do
A viewer SHALL read the app's `shared` data and read and write their own `mine`. An editor SHALL also write `shared`. Only an owner SHALL change grants, publish, restore, delete the app or export its data. No role SHALL change the app's code from the apps host.

#### Scenario: Viewer writes shared data
- **WHEN** a viewer's app calls `put` on the `shared` scope
- **THEN** the service refuses it and nothing is stored

#### Scenario: Editor tries to share
- **WHEN** an editor posts the sharing form for an app
- **THEN** the service refuses it

### Requirement: Only the owner shares, on the page
Grants SHALL be added, changed and revoked only by an owner, on the app's sharing page, through a form protected against cross-site requests. A revoked person SHALL lose access at their next request. No MCP tool SHALL change grants.

#### Scenario: Owner shares with an editor
- **WHEN** the owner adds `hal@example.com` as an editor of an app
- **THEN** that person can open the published version and write its `shared` data

#### Scenario: Owner revokes access
- **WHEN** the owner removes `hal@example.com` from an app's grants
- **THEN** that person's next request to the app is refused

#### Scenario: Agent tries to share
- **WHEN** an agent asks, through MCP, to grant access to an app
- **THEN** no tool exists for it, and the agent can only tell the person where the sharing page is

### Requirement: The Mini Apps area
The apps host's root SHALL list, for an owner, every app in the stack with its sharing state and whether a draft waits to be published, and, for anyone else, only the apps shared with them. The landing page on the lollo host SHALL link to it.

#### Scenario: Owner's list
- **WHEN** an owner opens the apps host's root
- **THEN** they see every app, which ones are shared, and which have an unpublished draft

#### Scenario: Invitee's list
- **WHEN** `hal@example.com`, a viewer of one app, opens the apps host's root
- **THEN** they see that one app under "Shared with you" and no other

### Requirement: Owner deletes an app
Only an owner SHALL delete an app, on its page, after a confirmation that says how many people have data in it. Deleting SHALL remove its versions, grants, data (every person's `mine` included) and snapshots.

#### Scenario: Delete a shared app
- **WHEN** the owner deletes an app in which three people have personal data
- **THEN** the confirmation says so before the delete, and afterwards nothing of the app remains and its URL answers "no access"
