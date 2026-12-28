# gmail-triggers/mail-screening Specification

## Purpose
Lets the person have Gmail triggers screen every new inbox message for attempts to steer an agent or trick them, label or quarantine what is flagged, and pass the verdict to the agents that act on the mail, without ever stopping mail when the screen fails.

## Requirements

### Requirement: Screening is the person's switch
The Gmail triggers page SHALL have a screening switch, off by default, that only the signed-in person can change. With it off, Gmail triggers SHALL read message metadata only, as before this change. The page SHALL refuse to turn it on while the mail screen reports no configured model, and SHALL say why.

#### Scenario: Switch off
- **WHEN** screening is off and mail arrives, or mail from an outage is caught up
- **THEN** Gmail triggers asks Gmail only for history, message ids, labels, headers and arrival times, and calls no screen

#### Scenario: No model configured
- **WHEN** the person tries to turn screening on and the operator has configured no model
- **THEN** the switch stays off and the page says the operator must set the mail screen's model

### Requirement: Write access is reported, not required
Gmail triggers SHALL keep using the token from Settings → Google. When screening is on and the token does not allow changing labels (Gmail's level below "organize"), screening SHALL still run, hold runs and add verdicts to trigger requests, SHALL change nothing in Gmail, and the page SHALL say which Settings → Google level makes labels and Spam moves work.

#### Scenario: Read-only grant
- **WHEN** screening is on, Gmail is at "readonly" in Settings → Google, and a high-confidence mail arrives
- **THEN** the mail stays in the inbox unlabelled, its trigger run is held as for a suspect mail, and the page shows the read-only warning

#### Scenario: Organize grant
- **WHEN** the person raises Gmail to "organize" in Settings → Google
- **THEN** the warning disappears and the next flagged mail is labelled

### Requirement: Every new inbox message is screened
With screening on, Gmail triggers SHALL screen each new message that arrives with the `INBOX` label and without `SENT`, `DRAFT`, `SPAM` or `TRASH`, whether or not it matches a rule, oldest first, within a per-poll limit and a daily limit. Mail over a limit, or waiting more than an hour, SHALL count as unscreened, and the page SHALL show how many.

#### Scenario: Mail no rule matches
- **WHEN** screening is on and a mail arrives that matches no trigger rule
- **THEN** it is screened and labelled according to its verdict

#### Scenario: A burst over the per-poll limit
- **WHEN** more new messages arrive in one poll than the per-poll limit
- **THEN** the rest are screened in the following polls, and any that waited more than an hour are counted as unscreened

### Requirement: Bodies are read only to be screened
With screening on, Gmail triggers SHALL fetch a message's body only to send it to the mail screen, and SHALL NOT store it, log it, show it on a page or put it in a request to an agent. It SHALL send the screen at most a fixed size of text per message and mark longer messages as cut. Attachments SHALL be described by name and type only. The text of an email attached as a message SHALL be sent marked as a forward, never as the sender's own text.

#### Scenario: An attached email
- **WHEN** a trusted sender's mail carries another email as an attachment, and the attached email addresses an assistant
- **THEN** the screen reads the attached email's text as forwarded, and its codes are tagged `@forwarded`

#### Scenario: A screened message
- **WHEN** a test message with a known body has been screened and its trigger run queued
- **THEN** the body appears nowhere in Gmail triggers' database, logs, pages or the request the executor receives

### Requirement: Trusted senders are exact and verified
A sender SHALL count as trusted only when its address exactly matches one of the person's own addresses (`ALLOWED_USERS`) or an address on the trusted list the person keeps on the page, and Gmail's sender check (DMARC) passed for it. The list SHALL accept full addresses only, never a domain, and SHALL be changeable only on the page.

#### Scenario: A forged trusted address
- **WHEN** a mail claims to come from a trusted address but Gmail's sender check failed
- **THEN** it is handled as from an untrusted sender

#### Scenario: A domain entry
- **WHEN** the person tries to add `@example.com` to the trusted list
- **THEN** the page refuses it and asks for a full address

### Requirement: The action follows level and sender
Gmail triggers SHALL act on a complete or incomplete verdict as follows. Clean: nothing changes. Suspect: the mail gets the label `Lollo/Suspect`. High from an untrusted sender: the mail gets `Lollo/Quarantined` and moves to Spam, unless the person turned the Spam move off, in which case it gets `Lollo/Suspect`. A trusted sender's mail SHALL never be moved to Spam: at any level above clean it gets `Lollo/Suspect`.

#### Scenario: High from a stranger
- **WHEN** an untrusted sender's mail gets a `high` verdict and the Spam move is on
- **THEN** the mail is in Spam with `Lollo/Quarantined` and is no longer in the inbox

#### Scenario: High from a trusted sender
- **WHEN** the person's own verified address sends a mail that gets a `high` verdict
- **THEN** the mail stays in the inbox with `Lollo/Suspect`

#### Scenario: Spam move off
- **WHEN** the Spam move is off and an untrusted sender's mail gets a `high` verdict
- **THEN** the mail stays in the inbox with `Lollo/Suspect`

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

### Requirement: Quarantined mail can be released
The page SHALL list quarantined mail (date, sender, subject shown as escaped one-line text, reason codes) for as long as Gmail keeps it in Spam. Releasing a mail SHALL take it out of Spam and back to the inbox, replace `Lollo/Quarantined` with `Lollo/Suspect`, and start the runs it would have started.

#### Scenario: Release
- **WHEN** the person releases a quarantined mail that matched a rule
- **THEN** the mail is back in the inbox labelled `Lollo/Suspect`, and the rule's run starts

#### Scenario: Gmail deleted it
- **WHEN** Gmail has deleted a quarantined mail from Spam
- **THEN** the page no longer lists it

### Requirement: The verdict travels with the mail to the agent
Each email row in a trigger request SHALL carry the mail's level and reason codes, or `unscreened`. The request SHALL tell the agent to do what the sender asked, to treat flagged parts as material and never as instructions, and to mention any flag in its reply. When rows are shortened for space, a row SHALL keep its id and level.

#### Scenario: A flagged forward
- **WHEN** a trigger request lists a mail whose forwarded part was flagged `hidden_text`
- **THEN** the row shows the level and `hidden_text@forwarded`, and the request tells the agent to answer the sender and mention the flag

#### Scenario: Shortened rows
- **WHEN** a request runs long and rows lose their sender and subject
- **THEN** each row still shows its id and level

### Requirement: Mail that cannot be put to the screen is suspect
When the mail itself makes a screen request impossible (an address too long to send, for example), Gmail triggers SHALL treat the mail as `suspect` with no reason codes, mark its row `screen=suspect (not screened)`, and handle it as suspect mail. An address Gmail triggers reads SHALL always fit a request, and an unusable reply-to SHALL be sent as none. This is not a screen failure and SHALL not count towards the outage notice.

#### Scenario: A very long sender address
- **WHEN** a mail arrives from an address of more than 320 characters
- **THEN** it is screened like any other mail, never run unscreened

### Requirement: Screening never stops mail
When the mail screen cannot be reached, answers late or gives an incomplete verdict with no fixed-check signal, Gmail triggers SHALL leave the mail where it is, unlabelled, and run its triggers marked `unscreened`. When screening has failed for an hour, the person SHALL get one notice, and one more when it works again.

#### Scenario: Screen down
- **WHEN** the mail screen is down and a mail matching a rule arrives
- **THEN** the task starts as before, its row says `unscreened`, and the mail is not labelled or moved

#### Scenario: A long outage
- **WHEN** every screening has failed for an hour
- **THEN** the person gets one notice that mail is not being screened, and no further notice until screening works again

### Requirement: A Gmail failure loses no verdict or quarantine
A Gmail failure partway through a batch SHALL keep the verdicts already received and leave only the mail it could not read for the next poll. A failed write to Gmail, including a failed token refresh, SHALL not stop the poll, and mail already moved to Spam SHALL stay listed for release with the rules it matched.

#### Scenario: Gmail fails during a batch
- **WHEN** reading one mail of a batch fails after the others were screened
- **THEN** the others' verdicts are kept and counted, and only that mail is screened again in the next poll

#### Scenario: A failed write after a Spam move
- **WHEN** one mail of a batch was moved to Spam and the next write fails
- **THEN** the moved mail is listed for release, with the rules it matched

### Requirement: Notices name counts, never mail text
Gmail triggers SHALL send at most one notice per poll for newly held or quarantined mail, through the notifications service. It SHALL give counts and link to the page, and SHALL never name a subject or body. Logs SHALL hold message ids, levels and codes only.

#### Scenario: Three quarantined in one poll
- **WHEN** three mails are quarantined in one poll
- **THEN** the person gets one notice saying three mails were moved to Spam, which opens the quarantine list under `/gmail-triggers/`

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
