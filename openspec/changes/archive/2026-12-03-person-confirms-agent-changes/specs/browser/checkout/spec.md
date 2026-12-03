# Spec Delta

## ADDED Requirements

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
