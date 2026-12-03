# browser/sessions Specification

## Purpose

Decides which sign-ins an agent's browser task starts with and what survives it: signed out by default, a sign-in with vault values only after the person's approval in the vault, and kept sign-ins only for the sites the person chooses.

## Requirements

### Requirement: Every task starts in a new isolated context
Each task SHALL get a new browser context that shares no cookies, storage, cache or service workers with any other task, and that is destroyed, with all its data, when the task ends.

#### Scenario: Two tasks at once
- **WHEN** one agent signs in to a site in task A and another agent opens the same site in task B
- **THEN** task B is not signed in

#### Scenario: Task ends
- **WHEN** a task ends
- **THEN** its context's cookies and storage are gone, apart from what kept sign-ins save (below)

### Requirement: Signed out unless the person keeps a sign-in
A new task SHALL start signed out of every site, except sites the person marked "keep me signed in" on `/browser/`. Agents SHALL have no tool to mark or unmark a site.

#### Scenario: Site not kept
- **WHEN** an agent signed in to `shop.example.com` in an earlier task and the person never chose to keep it
- **THEN** a new task opens `shop.example.com` signed out

#### Scenario: Agent tries to keep a sign-in
- **WHEN** an agent looks for a way to keep a sign-in
- **THEN** no tool offers it, and only the person's signed-in `/browser/` page can change it

### Requirement: Kept sign-ins are saved per site
For a site the person keeps, the browser SHALL save that site's cookies and storage when a task ends and load them into every new task. It SHALL save nothing for other sites. A site SHALL mean a registrable domain, such as `example.com` for `shop.example.com` and `accounts.example.com`.

#### Scenario: Person keeps a site
- **WHEN** the person marks `example.com` "keep me signed in" and a task signed in to `shop.example.com` ends
- **THEN** the next task opens `shop.example.com` signed in

#### Scenario: Other sites in the same task
- **WHEN** that same task also signed in to `other.test`, which is not kept
- **THEN** nothing of `other.test` is saved

#### Scenario: Overlapping tasks
- **WHEN** task A loads a kept sign-in, task B signs in again on that site and ends, and then A ends
- **THEN** B's newer sign-in stays saved, and a task that only loaded a sign-in without visiting the site saves nothing for it

### Requirement: Forgetting a kept sign-in
The person SHALL be able to forget one kept site, or all of them, on `/browser/`. Forgetting SHALL delete the saved data at once and stop saving the site, and tasks already open SHALL keep what they loaded until they end.

#### Scenario: Forget a site
- **WHEN** the person presses "forget" for `example.com`
- **THEN** its saved cookies and storage are deleted, the site is no longer kept, and the next task opens it signed out

#### Scenario: Forgotten while a task is open
- **WHEN** the person forgets a site, keeps it again, and a task opened before that ends
- **THEN** the task's old sign-in is not saved back

### Requirement: Sign-in with vault values goes through the vault's approval
The browser SHALL never request anything from the vault. An agent SHALL put a vault login's values into the browser only by piping `vault-run` and `vault-fill` into the secret and one-time-code tools, after the person approved the request on the vault page.

#### Scenario: Agent signs in with a vault login
- **WHEN** an agent needs to sign in to `shop.example.com`
- **THEN** it reads the login's public username and website from the vault's list, requests the password and, if needed, `totp` with a purpose naming the site and the task, and types the private values only after the person approves

#### Scenario: Browser and vault
- **WHEN** the browser runs
- **THEN** it makes no request to the vault, and the engine, where pages run, is not on a network with it

### Requirement: The person can sign in by hand
The person SHALL be able to sign in to a site themselves through the live view on `/browser/`, in a task's tab, without the vault.

#### Scenario: Person signs in for the agent
- **WHEN** an agent requests a hand-off because a site needs a sign-in and the person signs in through the live view
- **THEN** the agent continues in that task signed in, and the sign-in is kept only if the person keeps the site

### Requirement: Kept sign-ins are stated as shared within the stack
Docs SHALL state that every agent of the stack can use a kept sign-in without asking the vault, because agents share one app-server as root.

#### Scenario: Guide's security model
- **WHEN** a person reads the browser guide's security model
- **THEN** it says a kept sign-in is usable by every agent of their stack, and that keeping a site with a saved card lets agents spend there without a vault step

### Requirement: Kept sign-ins never hold a denied host
Saving and loading a kept site SHALL leave out every cookie and every origin's storage that belongs to a denied host (any stack's Lettuce or lollo host, or the Access team domain), even when the person keeps that host's registrable domain.

#### Scenario: Person keeps the stacks' own domain
- **WHEN** the person keeps `example.com`, and a task ends holding cookies for `shop.example.com` and `alfred-lollo.example.com`
- **THEN** the cookies of `shop.example.com` are saved and nothing of `alfred-lollo.example.com` is

#### Scenario: Tampered saved file
- **WHEN** a saved sign-in file for `example.com` contains a cookie of `alfred.example.com`
- **THEN** a new task does not load that cookie

### Requirement: Keeping the identity provider's site is warned about
When the person marks the identity provider's site (`google.com`) "keep me signed in" on `/browser/`, the page SHALL show a warning before saving. The warning SHALL say that agents can then sign in as the person to every site that offers "Sign in with Google", and that they reach Gmail, Drive and the account's settings in the browser only if the person also permits the whole account. Keeping it SHALL still be possible.

#### Scenario: Person keeps google.com
- **WHEN** the person turns on "keep me signed in" for `google.com`
- **THEN** the Sites page shows the warning, and the setting is saved once they confirm

#### Scenario: The warning names what is reachable
- **WHEN** the warning for `google.com` is shown
- **THEN** it names "Sign in with Google" on other sites, and names Gmail, Drive and the account's settings as reachable only with the whole-account switch

#### Scenario: Another site
- **WHEN** the person keeps `shop.test`
- **THEN** no identity-provider warning is shown

### Requirement: A kept identity provider sign-in is for sign-in pages only by default
In a task that loaded a kept sign-in of the identity provider's site, the service SHALL refuse every request to a host of that site other than the provider's sign-in pages and the paths other sites' sign-in forms need, unless the person permitted the whole account. A task that loaded no such sign-in SHALL NOT be limited.

#### Scenario: Signing in to another site
- **WHEN** `google.com` is kept, the whole account is not permitted, and an agent uses "Sign in with Google" on `shop.test`
- **THEN** the provider's sign-in pages load and the agent is signed in to `shop.test`

#### Scenario: Opening the person's mail
- **WHEN** `google.com` is kept, the whole account is not permitted, and an agent opens `https://mail.google.com/`
- **THEN** the page does not load and the agent reads nothing of the mailbox

#### Scenario: A sign-in page that sends the browser on
- **WHEN** a sign-in page of the provider redirects the tab to another host of `google.com`
- **THEN** the service refuses that page too, and no tool returns its content

#### Scenario: A task without the kept sign-in
- **WHEN** `google.com` is not kept and an agent opens a `google.com` page
- **THEN** the page loads, signed out, as before

### Requirement: Sign-in with the kept identity provider gives identity only
In a task limited to sign-in pages, the service SHALL refuse a request for the provider's authorisation page that asks for a scope other than the identity scopes (`openid`, `email`, `profile`), and one whose scopes it cannot read.

#### Scenario: A site asks for identity
- **WHEN** a site sends the tab to the authorisation page with the scopes `openid email profile`
- **THEN** the page loads

#### Scenario: A site asks for the person's mail
- **WHEN** a site sends the tab to the authorisation page with a scope that grants access to mail
- **THEN** the request is refused and the site gets no token

#### Scenario: Scopes that cannot be read
- **WHEN** an authorisation request carries no readable scope list
- **THEN** the request is refused

### Requirement: Only the person permits the whole account
The whole-account switch SHALL exist only for the identity provider's site, SHALL be off until the person turns it on, and SHALL change only on the person's Sites page, after a confirm step that shows the warning. No MCP tool SHALL read a way to change it or change it. Turning off "keep me signed in" or forgetting the site SHALL turn it off.

#### Scenario: The switch starts off
- **WHEN** the person keeps `google.com` and confirms
- **THEN** the whole account is not permitted

#### Scenario: A stack that kept google.com before this change
- **WHEN** the service starts with settings that keep `google.com` and hold no whole-account choice
- **THEN** the whole account is not permitted, and the kept sign-in is still loaded

#### Scenario: Permitting the whole account
- **WHEN** the person turns the switch on and ticks the confirm box
- **THEN** new tasks that load the kept sign-in are not limited

#### Scenario: Confirm box not ticked
- **WHEN** the person turns the switch on and does not tick the confirm box
- **THEN** nothing is saved and the warning is shown

#### Scenario: Forgetting the site
- **WHEN** the person forgets `google.com` and later keeps it again
- **THEN** the whole account is not permitted

#### Scenario: Another site
- **WHEN** the person looks at the row of `shop.test`
- **THEN** it has no whole-account switch

### Requirement: A refused identity provider page is reported
When the limit refuses a page, the tool result SHALL tell the agent that the kept sign-in is limited to sign-in pages and that the person can change it on the Sites page, and the audit log SHALL record the refusal with the task and the host, never with cookies, tokens or the request's query.

#### Scenario: The agent is told why
- **WHEN** an agent's navigation to `https://drive.google.com/` is refused
- **THEN** the tool result says the kept Google sign-in is limited to sign-in pages and names the Sites page

#### Scenario: The refusal is recorded
- **WHEN** a request is refused by the limit
- **THEN** the audit log has a record with the task and the refused host, and no query string

### Requirement: The guides state the limit's reach
The browser guide and the browser README SHALL say that the limit covers hosts of `google.com` only, that sites which sign in through Google (including Google's own under other domains) are reached as the person, and that the limit does not apply to a sign-in the person types during a hand-off.

#### Scenario: Reading the guide
- **WHEN** a person reads the kept sign-ins section of the browser guide
- **THEN** it says what the limit covers, what it does not, and how to permit the whole account
