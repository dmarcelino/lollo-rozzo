# Spec Delta

## ADDED Requirements

### Requirement: Every reply-to address counts
When Gmail triggers screens an email, it SHALL take into account every address in every reply-to header. The email SHALL be at least `suspect`, with the code `reply_to_differs`, when any of those addresses belongs to another domain than the sender's, or can't be read. An address whose domain is plain to read SHALL be judged by that domain, however long the name before the `@` is. An empty reply-to header SHALL count as none.

#### Scenario: A second address
- **WHEN** an email's reply-to holds the sender's own address and one at another domain
- **THEN** the email is flagged with `reply_to_differs`

#### Scenario: Two headers
- **WHEN** an email has two reply-to headers, and one address is at another domain
- **THEN** the email is flagged with `reply_to_differs`, whichever comes first

#### Scenario: An address that can't be read
- **WHEN** an email's reply-to is `"pay me"@evil.example`
- **THEN** the email is flagged with `reply_to_differs`

#### Scenario: A long name at the sender's domain
- **WHEN** an email from `notify@example.com` has a reply-to at `reply.example.com` with 80 characters before the `@`
- **THEN** the email is not flagged for its reply-to

#### Scenario: Several addresses at the sender's domain
- **WHEN** every reply-to address is at the sender's domain or a subdomain of it
- **THEN** the email is not flagged for its reply-to

### Requirement: A sender that can't be read is unverified
When Gmail triggers screens an email whose sender address is missing, can't be read or is given more than once, the email SHALL be at least `suspect`, with the code `sender_unverified`, and the sender SHALL be untrusted.

#### Scenario: An unusual address
- **WHEN** an email arrives from `"accounts payable"@example.com` and the screen finds nothing in its text
- **THEN** it gets the label `Lollo/Suspect`, and if it matched a trigger the page lists it under held mail with `sender_unverified`

#### Scenario: An apostrophe
- **WHEN** an email arrives from `o'brien@example.com`, Gmail verified it, and the screen finds nothing
- **THEN** it is clean, and the person can list that address as a trusted or a trigger's sender

#### Scenario: More was found
- **WHEN** the screen gives such an email a `high` verdict
- **THEN** it stays `high`, with `sender_unverified` among its codes

#### Scenario: The screen gave no answer
- **WHEN** the mail screen is down and such an email arrives
- **THEN** it is unscreened, like any other email: not labelled, and not held for its sender

## MODIFIED Requirements

### Requirement: Flagged mail from strangers waits for the person
A trigger run for an untrusted sender's mail at `suspect` SHALL wait on the page until the person releases it or dismisses it. Quarantined mail SHALL start no run. A trusted sender's mail SHALL never be held. Mail that is clean or unscreened SHALL run as before. When the person releases mail whose sender can't be read, its runs SHALL start within each rule's hourly limit, also on an "anyone" rule.

#### Scenario: Suspect mail on a rule
- **WHEN** an untrusted sender's suspect mail matches a rule
- **THEN** no task starts, the page lists it under held mail with its reason codes, and the person gets a notice

#### Scenario: The person releases it
- **WHEN** the person releases held mail on the page
- **THEN** the rule's run starts within its hourly limit, with the verdict in the request

#### Scenario: A held stranger on an anyone rule
- **WHEN** an untrusted new sender's mail on an "anyone" rule is held or quarantined
- **THEN** it uses none of the rule's new-sender places for the day and no notice says a task started; when the person releases it, it meets the new-sender limit as new mail would

#### Scenario: Releasing mail whose sender can't be read
- **WHEN** the person releases held or quarantined mail whose sender can't be read, and it matched an "anyone" rule
- **THEN** the rule's run starts, uses none of the rule's new-sender places, and the next mail with an unreadable sender is still held

#### Scenario: Forwarded by the person
- **WHEN** the person forwards a suspicious mail to the account from their own verified address, asking the agent's opinion, and a rule matches
- **THEN** the task starts at once and its request carries the verdict of the forwarded part
