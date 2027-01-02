# mini-apps/sharing Specification

## Purpose

Decides who may reach a Mini App and what each person may do with it: the owner, editors and viewers by email, the Mini Apps area, and the actions only the owner may take on the page.

## Requirements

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
Grants SHALL be added, changed and revoked only by an owner, on the app's page on the lollo host or by approving a request on the requests page, through forms protected against cross-site requests. A revoked person SHALL lose access at their next request. No MCP tool SHALL change grants.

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
The apps host's root SHALL list the apps the signed-in person can open: every app for an owner, only the apps shared with them for anyone else. For an owner it SHALL link to `/mini-apps/` on the lollo host. That page SHALL list every app with its sharing state, whether a draft waits to be published, and pending requests. The landing page SHALL link to `/mini-apps/`.

#### Scenario: Owner's list
- **WHEN** an owner opens `/mini-apps/` on the lollo host
- **THEN** they see every app, which ones are shared, which have an unpublished draft, and how many requests wait

#### Scenario: Owner on the apps host
- **WHEN** an owner opens the apps host's root
- **THEN** they see every app to open, and a link to manage them on the lollo host

#### Scenario: Invitee's list
- **WHEN** `hal@example.com`, a viewer of one app, opens the apps host's root
- **THEN** they see that one app under "Shared with you" and no other

### Requirement: Owner deletes an app
Only an owner SHALL delete an app, on its page on the lollo host, after a confirmation that says how many people have data in it. Deleting SHALL remove its versions, grants, requests, data (every person's `mine` included) and snapshots.

#### Scenario: Delete a shared app
- **WHEN** the owner deletes an app in which three people have personal data
- **THEN** the confirmation says so before the delete, and afterwards nothing of the app remains and its URL answers "no access"

### Requirement: Anyone with an email address may sign in to the apps host
The apps host's Access application SHALL admit any person who signs in with Google, or with Cloudflare's one-time PIN when the account has that login method. It SHALL use a policy of its own, separate from the `ALLOWED_USERS` policy of Lettuce's host and the lollo host. `lolloctl users` SHALL NOT change who that policy admits. Lettuce's host and the lollo host SHALL admit Google sign-ins only.

#### Scenario: Stranger signs in with a code
- **WHEN** `hal@example.com`, who has no Google account, no grant and is not in `ALLOWED_USERS`, signs in to the apps host with a one-time PIN
- **THEN** Access lets them through, and the service shows a "no access" page that names no app

#### Scenario: Same address, either method
- **WHEN** `hal@example.com` holds a grant and signs in once with Google and once with a one-time PIN
- **THEN** both sign-ins get the same grant and the same `mine` data

#### Scenario: Account without one-time PIN
- **WHEN** the Cloudflare account has no one-time PIN login method
- **THEN** the apps host admits Google sign-ins only, as before

#### Scenario: Other hosts stay closed
- **WHEN** `hal@example.com` opens Lettuce's host or the lollo host
- **THEN** Access offers no one-time PIN and refuses them as before

### Requirement: Owners manage apps on the lollo host
The owner's list of apps and each app's page (publish, sharing, versions, restore, export, delete), and the requests page, SHALL be served only under `/mini-apps/` on the lollo host, behind its `ALLOWED_USERS` policy. The apps host SHALL serve none of them. The app's shell SHALL link an owner to the app's page there.

#### Scenario: Owner manages from the app
- **WHEN** the owner taps **Manage** in an app's shell on the apps host
- **THEN** the app's page opens at `https://alfred-lollo.example.com/mini-apps/a/<id>`

#### Scenario: Old route on the apps host
- **WHEN** anyone requests `https://alfred-apps.example.com/a/<id>/manage`
- **THEN** no management page is served there

#### Scenario: Invitee on the lollo host
- **WHEN** `hal@example.com`, an editor of an app, opens `/mini-apps/` on the lollo host
- **THEN** Access refuses them before the request reaches the service
