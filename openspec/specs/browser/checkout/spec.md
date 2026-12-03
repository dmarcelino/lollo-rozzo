# browser/checkout Specification

## Purpose

Governs how an order is placed through the browser: held for the person's answer by default (take over, approve once, approve and allow the site, or decline), finished by an agent only on sites the person allows, and always notified and audited, with the real spending limits named honestly as the vault, the bank and the card.

## Requirements

### Requirement: Agents can hand off to the person
An agent SHALL be able to request a hand-off of a tab with a summary. The browser SHALL notify the person, show the hand-off on `/browser/` with its summary, task, site and current page, and let the agent wait for it to be marked done or declined.

#### Scenario: Agent hands off a checkout
- **WHEN** an agent has filled a cart and requests a hand-off with the summary "2 items, 34.90 EUR, delivery Tuesday"
- **THEN** the person gets a push notification, opens `/browser/`, sees the tab live, places the order or not, and marks the hand-off done or declined

#### Scenario: Agent learns the outcome
- **WHEN** the person marks the hand-off done
- **THEN** the agent waiting on it gets "done" and continues the task

#### Scenario: No answer
- **WHEN** the person does not answer before the hand-off's limit
- **THEN** the agent gets "no answer", and the tab stays open until the task ends

### Requirement: Checkout submits wait for the person by default
On a site the person has not allowed to finish checkouts, when the browser recognises that an agent's click or key would submit a checkout, it SHALL not perform it and SHALL hold it in a checkout hand-off for the person to answer.

#### Scenario: Agent clicks "Place order"
- **WHEN** an agent clicks a "Place order" button on a site that is not allowed
- **THEN** the click is not performed, a checkout hand-off holding it is created, and the tool result says the checkout waits for the person

#### Scenario: Agent presses a key instead of clicking
- **WHEN** an agent presses Enter in a checkout form's field, or Enter or Space on the "Place order" button, by ref or on the focused element in any frame
- **THEN** it is held in a checkout hand-off, as a click would be

### Requirement: The person answers a held checkout
A checkout hand-off's page SHALL offer to take over in the live view (and then mark it done), approve it once, approve it and allow the site to finish checkouts, or decline it. Approving SHALL be possible only on `/browser/`, never from a notification. The agent waiting on it SHALL get `approved`, `done` or `declined`.

#### Scenario: Approve once
- **WHEN** the person checks the order in the live view and presses "Place this order"
- **THEN** the browser clicks the held "Place order" button, the agent gets `approved`, and the site stays not allowed: the agent's next checkout there is held again

#### Scenario: Approve and allow the site
- **WHEN** the person presses "Place it and always allow" the site
- **THEN** the held action is performed, then the site's "may finish checkout" setting is turned on, and later checkouts there go ahead, notified and audited; if the press fails, the setting is not changed

#### Scenario: Approving from a notification
- **WHEN** the person gets the push notification of a held checkout
- **THEN** it opens the hand-off page and offers no approve action of its own

### Requirement: Approving performs the held action where it was held
Approving SHALL make the browser perform the held click or key on the element it was held on, once, and only when the tab is still on the page it was held on, the element is still in it, the person does not control the tab and no checkout was submitted on the tab since. Otherwise nothing SHALL be pressed and the hand-off SHALL stay open.

#### Scenario: The page changed
- **WHEN** the person approves after the tab left the page the checkout was held on, or the button is gone
- **THEN** nothing is pressed, the hand-off stays open, and the page suggests taking over

#### Scenario: Answered or ended while the browser presses
- **WHEN** the person declines, marks it done, or ends the task while the browser is pressing the approved action
- **THEN** the answer is refused, and once the press succeeded the checkout is still audited, notified and answered `approved`

#### Scenario: Approved twice
- **WHEN** a held checkout was already approved, declined or expired, or its task ended
- **THEN** approving it again does nothing

### Requirement: The person allows agents to finish checkouts per site
The person SHALL be able to allow, per site, that agents finish checkouts themselves, on `/browser/` only. Every site SHALL start not allowed. Agents SHALL have no tool to change it.

#### Scenario: Site allowed
- **WHEN** the person allows `shop.example.com` and an agent, asked in the chat to order, clicks "Place order" there
- **THEN** the click is performed

#### Scenario: Agent tries to allow a site
- **WHEN** an agent looks for a way to allow a site
- **THEN** no tool offers it

### Requirement: Every checkout submitted is notified and audited
Whenever the browser recognises a checkout submitted, by an agent or by the person in the live view, it SHALL send a push notification and record an audit entry with the task, site, page and time.

#### Scenario: Agent finishes a checkout
- **WHEN** an agent submits a checkout on an allowed site
- **THEN** the person is notified at once and the audit log shows it

#### Scenario: Person approves a held checkout
- **WHEN** the person approves a held checkout
- **THEN** the audit log shows the approval with who approved it and whether the site was allowed, and the checkout submitted

#### Scenario: Click that fails
- **WHEN** an agent's click on an allowed site's "Place order" button fails
- **THEN** no checkout is notified or recorded, and a later successful click is

#### Scenario: Page's own requests during a take-over
- **WHEN** a checkout page sends a fetch or XHR POST while the person has control
- **THEN** it is not counted as a checkout; only a form POST that navigates the tab is

### Requirement: Recognising a checkout is stated as a guess
Docs and the `/browser/` page SHALL say that recognising a checkout is a guess that can miss, so the default hand-off is advisory and not a block, and SHALL name the limits that do hold: the vault's approval for a card from the vault, the bank's confirmation, and the card's own limits.

#### Scenario: Guide's security model
- **WHEN** a person reads the checkout part of the browser guide
- **THEN** it says a misled agent can get past the hand-off on a page the browser does not recognise, and recommends a virtual or limited card and not keeping a sign-in where a card is saved

### Requirement: Payments with a vault card name the purchase
The agent skill SHALL tell agents to request a vault card with a purpose naming the shop, the items and the total, so that approving it is approving that purchase.

#### Scenario: Agent pays with a vault card
- **WHEN** an agent needs the person's card to finish a checkout on an allowed site
- **THEN** its vault request's purpose names the shop, the items and the total, and the card is typed through the secret tool on that shop's site only

### Requirement: No automatic retry of a checkout
The agent skill SHALL tell agents never to submit a checkout again after a failure or timeout without first checking the site's order history, and the audit log SHALL show every attempt.

#### Scenario: Checkout times out
- **WHEN** a checkout submit times out
- **THEN** the agent checks the order history before anything else, and the audit log lists the first attempt

### Requirement: A held checkout freezes the held site's session
While a checkout hand-off is pending, the browser SHALL refuse every acting tool (click, typing, selecting, key presses, secrets and codes) on a tab that is on the held site, in the held task and in any other task that loaded a kept sign-in for that site. It SHALL refuse opening or navigating a tab to that site in those tasks. Reading tools SHALL stay allowed.

#### Scenario: Agent changes the quantity on the held page
- **WHEN** an agent's "Place order" click on `shop.example.com` is held, and the agent then types a new quantity on the same tab
- **THEN** the typing is refused, the tool result says a checkout on that site waits for the person, and the page is unchanged

#### Scenario: Agent changes the cart from another tab
- **WHEN** a checkout on `shop.example.com` is held, and the agent clicks "Add to cart" on another tab of the same task that is on `shop.example.com`
- **THEN** the click is refused

#### Scenario: Agent opens the site in a new tab
- **WHEN** a checkout on `shop.example.com` is held, and the agent opens or navigates a tab of the same task to a `shop.example.com` page
- **THEN** it is refused

#### Scenario: Another task with the kept sign-in
- **WHEN** a checkout on `shop.example.com` is held, the person keeps `shop.example.com` signed in, and the agent clicks on a `shop.example.com` tab of another task, which loaded that sign-in
- **THEN** the click is refused

#### Scenario: Another task without the sign-in
- **WHEN** a checkout on `shop.example.com` is held, and another task that did not load a kept sign-in for it acts on `shop.example.com`
- **THEN** the action goes ahead as before

#### Scenario: Other sites and reading stay open
- **WHEN** a checkout on `shop.example.com` is held
- **THEN** the agent can still take snapshots and screenshots and scroll on every tab, and act on tabs on other sites

#### Scenario: The freeze ends with the hand-off
- **WHEN** the person approves, declines or marks done the held checkout, or it expires, or its task ends
- **THEN** acting on `shop.example.com` is allowed again

### Requirement: Closing the held tab withdraws the checkout
An agent SHALL be able to close the tab a checkout is held on while the hand-off is pending. Closing it SHALL end the hand-off as withdrawn, lift the freeze, and leave nothing for the person to approve; the agent waiting on it SHALL get `withdrawn`.

#### Scenario: Agent closes the held tab
- **WHEN** a checkout is held on tab `t1` and the agent closes `t1`
- **THEN** the tab closes, the hand-off ends as withdrawn, the person's page no longer offers to approve it, and `wait_handoff` answers `withdrawn`

#### Scenario: A new checkout after withdrawing
- **WHEN** the agent then opens the site again and clicks "Place order"
- **THEN** a new checkout hand-off is created, as for any checkout
