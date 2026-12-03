# Spec Delta

## MODIFIED Requirements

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

## ADDED Requirements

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
