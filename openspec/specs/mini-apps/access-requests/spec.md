# mini-apps/access-requests Specification

## Purpose
Lets a signed-in person whom an app refuses ask its owner for access, without learning whether the app exists, and lets the owner approve or decline each request on the lollo host.

## Requirements

### Requirement: A refused person can ask for access
The "no access" page of every app route SHALL offer a **Request access** button to a signed-in person who is neither an owner nor holds a grant. The button SHALL be shown whether or not the app exists, and SHALL post a form protected against cross-site requests. The apps host's start page, which names no app, SHALL NOT offer it.

#### Scenario: Stranger opens a shared link
- **WHEN** `hal@example.com`, with no grant, opens `https://alfred-apps.example.com/a/<id>/`
- **THEN** the "no access" page names no app and offers **Request access**

#### Scenario: Unknown app
- **WHEN** `hal@example.com` opens `/a/<id>/` for an id no app has
- **THEN** the page is the same as for an existing app, button included

#### Scenario: Cross-site post
- **WHEN** a page on another site posts the request form with the person's cookie
- **THEN** the service refuses it and stores nothing

### Requirement: The answer never shows whether the app exists
Pressing **Request access** SHALL give the same status, page and headers whether the app exists, the person already asked, was declined, or hit a limit. The service SHALL send that answer before notifying anyone.

#### Scenario: Request for an existing app
- **WHEN** `hal@example.com` presses **Request access** on an existing app
- **THEN** the page says "Request sent" and that access starts when the owner approves

#### Scenario: Request for an unknown app
- **WHEN** `hal@example.com` presses **Request access** for an id no app has
- **THEN** the answer is byte for byte the one for an existing app, and nothing is stored or sent

#### Scenario: Asked twice
- **WHEN** `hal@example.com` presses **Request access** again while their request is pending
- **THEN** the answer is the same, and no second request or notification is made

### Requirement: Requests are stored only for existing apps
For an existing app, the service SHALL store one pending request per person, keyed by the email the Access token carries, compared lower-cased. It SHALL never take the email from the form. A request SHALL expire 14 days after it was made. Deleting the app SHALL delete its requests.

#### Scenario: Email from the token
- **WHEN** a request form names `lucius@example.com` while the token carries `hal@example.com`
- **THEN** the stored request is for `hal@example.com`

#### Scenario: Old request
- **WHEN** a request has been pending for 14 days
- **THEN** it no longer appears on the requests page, and the person may ask again

### Requirement: Requests are limited
An app SHALL hold at most 20 pending requests; further requests SHALL be dropped. A person whom the owner declined SHALL NOT be able to make a request for that app for 30 days. A person who already has a grant, or is an owner, SHALL never be stored as a request. Every dropped request SHALL get the same answer as a stored one.

#### Scenario: Flood of requests
- **WHEN** 25 different people ask for access to one app within an hour
- **THEN** the first 20 are stored, the other 5 get "Request sent" and are dropped

#### Scenario: Declined person asks again
- **WHEN** the owner declined `hal@example.com` 10 days ago and they press **Request access** again
- **THEN** they get "Request sent", and nothing is stored or sent

### Requirement: The owner is notified
When a request is stored, the service SHALL ask the notifications service to notify the stack's devices, with the requester's email and the app's name in the body and a link to the requests page. It SHALL send at most one notification per app per hour; requests in between SHALL wait on the requests page. A request SHALL be stored even when the notification fails.

#### Scenario: First request
- **WHEN** `hal@example.com` asks for access to the app "Budget"
- **THEN** the owner's devices get a Mini Apps notification saying `hal@example.com` asks to use "Budget", which opens the requests page when tapped

#### Scenario: Second request within the hour
- **WHEN** `lucius@example.com` asks for access to "Budget" ten minutes after `hal@example.com` did
- **THEN** no second notification is sent, and both requests are on the requests page

#### Scenario: Notifications service down
- **WHEN** the notifications service does not answer
- **THEN** the request is still stored and shown on the requests page

### Requirement: The owner approves or declines on the requests page
The requests page on the lollo host SHALL list every pending request with the requester's email, the app's name and when they asked. For each, the owner SHALL choose the role (`viewer` or `editor`) and approve, or decline. Approving SHALL add the grant, as sharing does, and remove the request. It SHALL be refused when the app has reached its grant limit. Declining SHALL remove the request and keep the refusal for 30 days.

#### Scenario: Approve as editor
- **WHEN** the owner approves `hal@example.com`'s request for "Budget" as editor
- **THEN** `hal@example.com` can open the published version and write its shared data at their next request, and the request is gone

#### Scenario: Grant limit reached
- **WHEN** the owner approves a request on an app that already has 50 grants
- **THEN** the page refuses it, naming the limit, and the request stays pending

#### Scenario: Decline
- **WHEN** the owner declines `hal@example.com`'s request
- **THEN** the request is gone, and `hal@example.com` is not told and cannot ask again for 30 days

### Requirement: The owner sees what waits
The owner's list of apps and each app's page on the lollo host SHALL show how many requests are pending.

#### Scenario: Pending count
- **WHEN** two requests wait for "Budget"
- **THEN** the owner's list shows "2 requests" next to "Budget", linking to the requests page

### Requirement: Requests stay out of logs and agents' reach
The service's logs SHALL carry an app id and the outcome of a request, never the requester's email. No MCP tool SHALL list, approve or decline requests.

#### Scenario: Request logged
- **WHEN** `hal@example.com` asks for access to an app
- **THEN** the log line names the app id and "request stored", and no email address
