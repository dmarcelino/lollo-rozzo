# outlook/teams-self-messages Specification

## Purpose

Lets agents write to the person in the person's own Teams chat with themselves, for alerts and for drafts to copy elsewhere, always marked as an agent's and never reaching anyone else.

## Requirements

### Requirement: No message is sent during a pause
After Microsoft Graph asked to slow down, `teams_message_user` SHALL send nothing until that time is over, SHALL say that nothing was sent and how long is left, and SHALL NOT send the message later by itself.

#### Scenario: A message during a pause
- **WHEN** Graph asked for a pause of 30 seconds and an agent writes to the person 10 seconds later
- **THEN** nothing is sent, and the answer says so and to try again in 20 seconds

### Requirement: Agents can write to the person
At `self-messages`, `teams_message_user` SHALL send one message to the connected account's own chat with itself. The level and the account SHALL be checked each time it runs, and again right before the message is sent. Below that level the tool SHALL send nothing, and SHALL say that it needs Teams at `self-messages`, which the person can set on the Outlook page.

#### Scenario: An alert
- **WHEN** Teams is at `self-messages` and an agent named `Lucius` sends "Remember to buy the milk"
- **THEN** the message is in the person's own chat, and the answer says that it was sent

#### Scenario: Only reading is allowed
- **WHEN** Teams is at `readonly` and an agent calls the tool
- **THEN** nothing is sent and the answer names the level it needs

#### Scenario: The level is lowered during the call
- **WHEN** the person sets Teams to `readonly` while the call waits for a token
- **THEN** nothing is sent

### Requirement: A message reaches nobody but the person
The tool SHALL take no chat, recipient or address, and SHALL refuse an argument it doesn't know instead of leaving it out. The sidecar SHALL send messages to one fixed chat, the person's own, whatever the arguments hold.

#### Scenario: An agent names a colleague
- **WHEN** an agent calls the tool with a text and `to: "hal@example.com"` or a chat's id
- **THEN** nothing is sent and the answer says that the tool writes only to the user

#### Scenario: Every call against a recording Microsoft
- **WHEN** the tool runs with any text and any name, chat ids and addresses included
- **THEN** each message went to the person's own chat and to no other address

### Requirement: Every message says which agent it is from
The tool SHALL require the agent's name. The sidecar SHALL begin every message with a line of its own in italics, `from <name>:`, and the text SHALL start on the line after it. The name SHALL be one line of at most 80 characters, shown as typed, without styles or characters a reader can't see. The tool's description, the page and the guide SHALL say that the name is the agent's claim.

#### Scenario: The first line
- **WHEN** an agent named `Lucius` sends "Remember to buy the **milk**"
- **THEN** the person reads "from Lucius:" in italics, and below it the text with "milk" in bold

#### Scenario: No name
- **WHEN** an agent sends a text with an empty name, or one of only spaces or unseen characters
- **THEN** nothing is sent and the answer asks for the name

#### Scenario: A name with markup
- **WHEN** the name is `<b>Lucius</b>` or `**Lucius**`, or holds a line break
- **THEN** the first line shows those characters as typed, on one line

### Requirement: A text can hold simple styles
The text SHALL be read as Markdown. Bold, italic, strikethrough, bulleted and numbered lists, quotes, inline code and code blocks SHALL be shown as such, and line breaks SHALL be kept. Anything else, such as HTML, headings and tables, SHALL be shown as typed.

#### Scenario: A draft with a list
- **WHEN** the text holds a paragraph, a list of two points and a word in bold
- **THEN** the person sees the paragraph, two bullets and the bold word

#### Scenario: HTML in the text
- **WHEN** the text holds `<span style="font-size:0">hidden</span>`, `<img src="https://example.com/x">` or `<script>`
- **THEN** the person reads those characters as typed, and nothing is loaded or hidden

### Requirement: A message tells no one else
A message SHALL hold no mention, attachment, picture or card. An `@name` or Teams' own markup for a mention SHALL be shown as typed.

#### Scenario: Markup for a mention
- **WHEN** the text holds `<at id="0">Hal</at>` or `@Hal`
- **THEN** it is shown as typed and nobody is notified

### Requirement: A link shows its address
A link with words of its own SHALL be shown as the words followed by the whole address. Only an `http` or `https` address SHALL be made a link, and what it opens SHALL be exactly the address shown. A picture SHALL be shown as its description and address, and never loaded.

#### Scenario: Words over an address
- **WHEN** the text holds `[invoice](https://example.com/x)`
- **THEN** the person reads "invoice (https://example.com/x)", and only the address is a link

#### Scenario: Words that look like another address
- **WHEN** the text holds `[https://example.com](https://example.org/x)`
- **THEN** `https://example.org/x` is shown in full, and nothing that can be clicked opens an address it does not show

#### Scenario: An address of another kind
- **WHEN** the text holds `[open](javascript:alert(1))` or `[open](file:///x)`
- **THEN** both the word and the address are plain text

### Requirement: Text a reader can't see is taken out or refused
Characters a reader can't see SHALL be taken out of the text. An empty text, or one too long for a message, SHALL be refused with the reason, and nothing SHALL be sent. The sidecar SHALL NOT shorten a text by itself.

#### Scenario: A text that is too long
- **WHEN** the text is over the limit
- **THEN** nothing is sent and the answer gives the limit

#### Scenario: Characters that can't be seen
- **WHEN** the text holds zero-width characters or a mark that reverses the reading order
- **THEN** the message is sent without them

### Requirement: The chat is marked unread after a message
After a message was sent, the sidecar SHALL ask Microsoft once to mark the person's own chat unread from that message on. When that fails, the answer SHALL say that the message was sent and that it may not show as unread, and SHALL tell the agent not to send it again. It SHALL NOT mark any other chat.

#### Scenario: Sent and marked
- **WHEN** a message was sent and Microsoft accepts the mark
- **THEN** the chat shows as unread for the person

#### Scenario: Two messages in a row
- **WHEN** an agent sends a second message before the person has read the first
- **THEN** the chat still shows as unread, and both messages are there

#### Scenario: The mark fails
- **WHEN** the message was sent and Microsoft refuses the mark or does not answer
- **THEN** the answer says that it was sent, may not show as unread, and is not to be sent again

### Requirement: A message is not repeated when its outcome is unknown
The sidecar SHALL send a message again only when Microsoft refused it for an expired token, once, after a renewal. When it is not known whether a message was sent, also because the call ran out of time, the answer SHALL say so, and that the user can look in their own chat. When Microsoft asks to slow down, the answer SHALL give the wait it asked for.

#### Scenario: No answer
- **WHEN** the message was sent and no answer comes
- **THEN** it is sent once only, and the answer says that it is not known whether it arrived

#### Scenario: An expired token
- **WHEN** Microsoft answers 401
- **THEN** the token is renewed and the message sent once more

#### Scenario: Too many messages
- **WHEN** Microsoft answers 429 with a wait of 30 seconds
- **THEN** nothing is sent again and the answer says to try again in 30 seconds

### Requirement: The person's own chat stays closed to reading
No level SHALL let an agent read, list or search the person's own chat, nor SHALL the tool's answer give anything of it but what this call did.

#### Scenario: An agent asks for the chat
- **WHEN** Teams is at `self-messages` and an agent reads `48:notes`
- **THEN** it gets the same answer as for a chat that does not exist

### Requirement: What agents write is not logged
No log line SHALL hold a message's text, the agent's name or an id Microsoft gave for the message.

#### Scenario: Canaries in the logs
- **WHEN** messages with known texts and names are sent, refused and left without an answer
- **THEN** no log line holds any of them
