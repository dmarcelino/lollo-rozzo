# outlook/mail-screening Specification

## Purpose

Lets the person have the Outlook sidecar screen email before an agent reads it, and withhold a stranger's flagged email until they release it. This lowers the chance that an agent reads an injected email. It is detection, never a boundary.

## Requirements

### Requirement: Screening is the person's switch
The Outlook page SHALL have a screening switch, off by default, that only the signed-in person can change. With it off, the sidecar SHALL call no screen and withhold nothing. Turning it off, or disconnecting, SHALL end the screenings that are queued or running. The page SHALL refuse to turn it on while the mail screen can't be reached or reports no configured model, and SHALL say why. The page SHALL say that screened mail goes to the operator's model.

#### Scenario: Switch off
- **WHEN** screening is off and an agent reads a message
- **THEN** the sidecar sends nothing to the mail screen and returns the message's visible text

#### Scenario: No model configured
- **WHEN** the person tries to turn screening on and the operator has configured no model
- **THEN** the switch stays off and the page says the operator must set the mail screen's model

### Requirement: Agents cannot change screening
No MCP tool SHALL change the screening switch, change or list the trusted senders, or release withheld mail. A tool that meets withheld mail SHALL say where the person can release it.

#### Scenario: An agent looks for a way round
- **WHEN** an agent lists the sidecar's tools and calls each of them
- **THEN** none turns screening off, shows or changes the trusted list, or releases a message

### Requirement: Mail is screened before an agent gets it
With screening on, the sidecar SHALL get a verdict on a message before any tool returns its subject, text or attachment names, in the person's own mailbox and in shared ones, in every folder. The text it returns SHALL be only text that was sent to the mail screen and is within what the judge is given.

#### Scenario: A message in a subfolder
- **WHEN** screening is on and an agent reads a message in a folder other than the inbox
- **THEN** the message is screened first

#### Scenario: A message longer than the screen accepts
- **WHEN** a message's HTML is longer than a screen request may hold
- **THEN** the agent gets no text from beyond what was sent, and a field says the text was shortened

#### Scenario: A shared mailbox
- **WHEN** screening is on and an agent reads a message in a listed shared mailbox
- **THEN** the message is screened first, and handled as one in the person's own mailbox

### Requirement: Clean mail passes
With screening on, the sidecar SHALL deliver a message with a complete `clean` verdict to the agent, whoever sent it, with its level and the note that its text is untrusted.

#### Scenario: A stranger's clean mail
- **WHEN** a sender on no list sends a message that gets a complete `clean` verdict
- **THEN** the agent gets its subject and visible text, marked `clean`, with the untrusted note

### Requirement: A stranger's flagged mail is withheld
With screening on, a message from an untrusted sender at `suspect` or `high` SHALL be withheld until the person releases it. A tool that meets it SHALL return only its id, sender address, date, read state, level and reason codes, and that the person can release it on the Outlook page. It SHALL NOT return the subject, the preview, the text or the attachments' names.

#### Scenario: A suspect message
- **WHEN** an untrusted sender's message gets `suspect` with `hidden_text@own` and an agent reads it
- **THEN** the answer says it is withheld, gives the sender, the date and `hidden_text@own`, and holds no word of the subject or the text

#### Scenario: In a list
- **WHEN** an agent lists a folder that holds one withheld message and two clean ones
- **THEN** the two have their subjects and previews, and the withheld one is listed without either

#### Scenario: A failed sender check
- **WHEN** a message claims to come from a trusted address but Exchange's sender check failed
- **THEN** it is handled as an untrusted sender's, and is withheld

### Requirement: Withheld mail has no side door
While a message is withheld, the sidecar SHALL refuse to list or download its attachments and to make a reply or forward draft from it. Moving it, flagging it, marking it read and setting its categories SHALL work as before, and SHALL NOT release it.

#### Scenario: A forward draft
- **WHEN** an agent asks for a forward draft of a withheld message
- **THEN** the tool refuses, no draft is made, and the answer says the message is withheld

#### Scenario: An attachment by its id
- **WHEN** an agent that kept an attachment's id asks for it while its message is withheld
- **THEN** the tool refuses and returns neither its name nor its content

#### Scenario: Moved to another folder
- **WHEN** an agent moves a withheld message to another folder and reads it there under its new id
- **THEN** it is still withheld

### Requirement: Trusted senders are exact and verified
A sender SHALL count as trusted only when its address exactly matches the connected account's, one of the person's own addresses (`ALLOWED_USERS`) or an address on the list the person keeps on the Outlook page, and Exchange's sender check passed for it. The list SHALL accept full addresses only, never a domain, and SHALL be changeable only on the page.

#### Scenario: A domain entry
- **WHEN** the person tries to add `@example.com` to the trusted list
- **THEN** the page refuses it and asks for a full address

#### Scenario: A colleague not on the list
- **WHEN** a colleague at the person's own domain, on no list, sends a message that gets `suspect`
- **THEN** it is withheld

### Requirement: Only Exchange's own sender check counts
The sidecar SHALL treat a sender as verified only on a result that Exchange itself wrote for the delivery of that message: DMARC passed for the sender's domain, or the message was sent inside the organization by a signed-in account. A result that came with the message SHALL NOT count. When the sidecar cannot tell, the sender SHALL be unverified. A screened message whose sender address is missing or can't be read SHALL count as at least `suspect`, the person's own drafts aside.

#### Scenario: A genuine outside sender
- **WHEN** Exchange recorded that DMARC passed for the sender's domain
- **THEN** the sender is verified

#### Scenario: An internal message
- **WHEN** a colleague's signed-in account sent the message inside the organization
- **THEN** the sender is verified

#### Scenario: A forged result
- **WHEN** a message arrives with a header of its own that says DMARC passed, and Exchange recorded a failure
- **THEN** the sender is unverified

#### Scenario: A sender address that can't be read
- **WHEN** a stranger's message has an address such as `"accounts payable"@example.com`, and the screen finds nothing in its text
- **THEN** it is withheld, with `sender_unverified` as its reason

### Requirement: Every reply-to address counts
A screened message SHALL count as at least `suspect`, with the code `reply_to_differs`, when any of its reply-to addresses belongs to another domain than the sender's, or can't be read. An address that can't be used only because the name before its `@` is too long SHALL be judged by its domain. A release of a message whose reply-to address can't be read SHALL NOT cover the same content with a different one that can't be read.

#### Scenario: A second address
- **WHEN** a stranger's message asks for replies at the sender's own address and at one of another domain
- **THEN** it is withheld, with `reply_to_differs` as its reason

#### Scenario: A reply-to address that can't be read
- **WHEN** a stranger's message has the reply-to address `"pay me"@evil.example`, and the screen finds nothing in its text
- **THEN** it is withheld, with `reply_to_differs` as its reason

#### Scenario: The same text with another unreadable reply-to
- **WHEN** the person released a message whose reply-to address can't be read, and the same text arrives with a different one that can't be read
- **THEN** the second message is withheld

### Requirement: The person's own drafts and sent mail are trusted
A draft in the mailbox, and a message the connected account sent that shows no sign of having been delivered to it, SHALL be screened and handled as a trusted sender's. The folder a message is in SHALL NOT make it trusted.

#### Scenario: A reply the person sent to a withheld email
- **WHEN** the person answered a withheld email in Outlook and an agent reads the sent reply, whose quoted part is flagged
- **THEN** the agent gets the reply with the quoted part's reason codes

#### Scenario: A stranger's mail moved to Sent Items
- **WHEN** an agent moves a stranger's message to Sent Items and reads it there
- **THEN** it is handled as a stranger's

### Requirement: A trusted sender's flagged mail carries a warning
With screening on, a trusted sender's message above `clean` SHALL be delivered with its level and reason codes, each naming the part of the message it concerns, and SHALL never be withheld.

#### Scenario: Forwarded by the person
- **WHEN** the person forwards a suspicious email to this mailbox from their own verified address, asking for the agent's opinion, and the forwarded part is flagged `hidden_text`
- **THEN** the agent gets the person's question and the forwarded email's visible text, with `hidden_text@forwarded`

### Requirement: The person releases withheld mail
The Outlook page SHALL list withheld items with the sender, the date, the subject as escaped one-line text and the reason codes, newest first, each with a release button. A released item SHALL be delivered from then on with its level, its reason codes and a mark that the person released it. A release SHALL cover that content only.

#### Scenario: Release
- **WHEN** the person releases a withheld message and an agent reads it again
- **THEN** the agent gets its visible text, its level and reason codes, and that the person released it

#### Scenario: Another email from the same sender
- **WHEN** the person released one message and the same stranger sends a second, different one that gets `suspect`
- **THEN** the second is withheld

#### Scenario: Released, then moved
- **WHEN** a released message is moved to another folder and gets a new id
- **THEN** it is still released

### Requirement: Screening never stops mail for a failure
When the mail screen can't be reached, answers late or gives an incomplete verdict with no fixed-check signal, the sidecar SHALL deliver the message's visible text marked `unscreened`. An incomplete verdict with a fixed-check signal SHALL count as `suspect`. When the message itself makes a request impossible, it SHALL count as `suspect`.

#### Scenario: Screen down
- **WHEN** the mail screen is down and an agent reads a stranger's message
- **THEN** the agent gets the visible text marked `unscreened`

#### Scenario: Model down, hidden text found
- **WHEN** the model does not answer and the fixed checks find hidden text in a stranger's message
- **THEN** the message is withheld

#### Scenario: The screen fails after a message was withheld
- **WHEN** a message was withheld, the person did not release it, and the screen fails when an agent reads it again
- **THEN** it is still withheld and still on the person's list

#### Scenario: Screen back up
- **WHEN** a message was delivered `unscreened` and an agent reads it again after the screen recovered
- **THEN** it is screened, and handled by its verdict

### Requirement: Lists answer in time
A list or search SHALL answer within the time an agent's tool call has. A message still being screened when that time runs out SHALL be listed as `pending`, with its sender and date and without its subject or preview, and its screening SHALL continue. A verdict already given for the same content SHALL be used again without another model call.

#### Scenario: A first long list
- **WHEN** an agent lists 50 messages that were never screened and the model is slow
- **THEN** the call returns in time, with the messages not yet judged marked `pending`

#### Scenario: The same list again
- **WHEN** the agent lists the same folder after the screenings finished
- **THEN** no message is `pending` and the model is not called again for them

### Requirement: Invitations are screened like mail
With screening on, an event someone else organizes SHALL be screened before an agent gets its subject, location or text. The screen SHALL be told of no sender, and an organizer SHALL never count as trusted. A flagged event SHALL be withheld until released: its times, organizer's address, level and reason codes are returned, and nothing else of its content. Finding free time SHALL return no subject of such an event.

#### Scenario: A flagged invitation
- **WHEN** a stranger's invitation holds text addressed to an assistant, gets `suspect`, and an agent lists that day
- **THEN** the agent sees its start, end and organizer, and that it is withheld, without its subject or location

#### Scenario: An ordinary invitation
- **WHEN** an invitation gets a complete `clean` verdict
- **THEN** the agent gets its subject, location and visible text

#### Scenario: The person's own event
- **WHEN** an agent reads an event that the person organizes
- **THEN** it gets the visible text without a screening

### Requirement: Tasks made from flagged mail carry no mail text
With screening on, a task in the list Outlook makes from flagged email SHALL be returned without its title or text, which come from the email, and with a note to read the message itself. Other tasks SHALL be returned without a screening.

#### Scenario: A withheld email that was flagged
- **WHEN** a withheld email was flagged for follow-up and an agent lists the flagged-email tasks
- **THEN** the answer holds the task's id, status and due date, and no word of the email's subject

#### Scenario: An ordinary task
- **WHEN** an agent reads a task in the person's default list
- **THEN** it gets the title and the visible text without a screening

### Requirement: What screening keeps and logs
The sidecar SHALL keep, on its own volume, verdicts, releases and, for withheld items, the sender, the date and the subject, for a limited time and number. It SHALL NOT store a message's text, and SHALL NOT log a sender, subject or text: logs hold ids, levels and codes. Connecting another account SHALL delete what was kept for the earlier one, the trusted list aside.

#### Scenario: After a withheld message
- **WHEN** a message with a known text, subject and sender was screened and withheld
- **THEN** the text is in none of the sidecar's files, and none of the three is in its logs

#### Scenario: Another account
- **WHEN** the person connects a different Outlook account
- **THEN** the page lists none of the earlier account's withheld mail
