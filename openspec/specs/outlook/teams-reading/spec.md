# outlook/teams-reading Specification

## Purpose

Lets agents list, read and search the person's Teams chats with people inside their organization, except the chats the person keeps private, and the chats with people from outside that the person allows, for reading only, and says plainly that nothing checks what those chats say.

## Requirements

### Requirement: Every tool checks what the person allows
Every Teams tool SHALL check, each time it runs, that Teams lets agents read chats, and that each chat it gives anything of is allowed: a chat and not a channel, not marked private, and either without anyone from outside the organization or allowed by the person. Only the page SHALL change what is allowed.

#### Scenario: Marked private between two calls
- **WHEN** an agent has read a chat and the person then marks it private
- **THEN** the next call for that chat is refused, one with an earlier cursor included

#### Scenario: A new chat
- **WHEN** a colleague starts a new chat with the person
- **THEN** agents can read it without the person allowing it first

### Requirement: Chats with people from outside need the person's permission
A chat SHALL be allowed without the person's permission only when every member is known to belong to the person's organization and is not a guest. Any other chat, one where that can't be told for a member included, SHALL be left out until the person allows that chat on the page. The permission SHALL be for the chat, whoever joins it later. A chat whose members can't be read at all SHALL be left out also with the permission.

#### Scenario: A customer in a meeting chat
- **WHEN** a meeting chat has nine colleagues and one member of another organization, and the person has not allowed it
- **THEN** it is not listed, not readable by its id and not found by a search

#### Scenario: A guest of the organization
- **WHEN** a group chat has a member who is a guest in the person's own organization, and the person has not allowed it
- **THEN** the chat is left out

#### Scenario: Someone from outside joins a chat of colleagues
- **WHEN** a person from outside is added to a chat that agents could read
- **THEN** the chat is left out once its members are read again, until the person allows it

#### Scenario: An allowed chat
- **WHEN** the person has allowed a chat with a customer
- **THEN** agents can list, read and search it, and the customer's messages are given under the customer's name

#### Scenario: A large chat
- **WHEN** a chat has more members than Microsoft gives in one answer
- **THEN** the rest are asked for before anything of the chat is given, in an allowed chat too, and the chat is left out if that fails

### Requirement: Members are checked in the directory
The chat's own list of members SHALL NOT be enough to allow a chat: the sidecar SHALL also check each member's sign-in name in Microsoft's directory. An account from outside that was added to the organization SHALL count as someone from outside, whether or not the chat marks it as a guest. A sign-in name SHALL NOT be given to an agent, shown on the page or logged.

#### Scenario: An outside account the chat does not mark
- **WHEN** a member has the person's organization and no guest role in the chat, and the directory gives a sign-in name with `#EXT#`
- **THEN** the chat is left out until the person allows it

#### Scenario: The directory does not answer for a member
- **WHEN** the sign-in name of a member can't be looked up, or comes back empty
- **THEN** the chat is left out unless the person allowed it, and the member is looked up again at a later call

### Requirement: Only messages of present members are given
In an allowed chat, a message SHALL be given with its text only when its sender is a member of the chat now. Another person's message SHALL be shown only as one that was left out, with its time.

#### Scenario: Someone from outside was removed
- **WHEN** a member of another organization wrote in a chat of colleagues and was then removed from it
- **THEN** the chat can be read, and that person's messages show only that a message was left out

#### Scenario: Someone joins while the chat is read
- **WHEN** a person from outside is added to a chat of colleagues and writes after its members were last checked
- **THEN** no text of that message is given

### Requirement: A refused chat looks like one that does not exist
A tool SHALL answer the same for the id of a private chat, a chat with people from outside that the person has not allowed, a channel, and a chat that does not exist or the person is not in. No list or search SHALL say that a chat or a match was left out, nor give a total that counts it. The tools' descriptions SHALL say in general that such chats are left out, and that the person can allow a chat with people from outside on the page.

#### Scenario: The id of a private chat
- **WHEN** an agent asks for the id of a private chat and for one that does not exist
- **THEN** both answers are the same but for the id

#### Scenario: Special feeds and links to a message
- **WHEN** an agent gives `48:notifications`, `48:notes`, a channel's id, or a chat's id followed by `;messageid=1`
- **THEN** the tool refuses it with that same answer

### Requirement: The Teams reading tools only read
To list, read and search chats, the sidecar SHALL ask Microsoft Graph only with `GET`, and only for chats, their members and messages, and those members' sign-in names. The one other request SHALL be Microsoft's search, if it is used: a `POST` of a search to one fixed address. No reading tool SHALL send, change, delete, react or mark anything as read or unread, whatever Teams' level.

#### Scenario: Every tool against a recording Microsoft
- **WHEN** each Teams reading tool runs with valid arguments, at `readonly` and at `self-messages`
- **THEN** Graph has received only `GET` requests for those things, and any `POST` went to the search address alone

#### Scenario: An id that is a path
- **WHEN** an agent gives `19:x@thread.v2/../../me/messages` as a chat's id
- **THEN** the tool refuses it and sends no request

### Requirement: Agents can list chats
`teams_list_chats` SHALL give the allowed chats, the newest activity first and page by page, each with its id, its kind, its topic or its members' names, and the time of its last message. It SHALL take words to filter by topic or member name, and SHALL NOT give any message's text.

#### Scenario: A one-to-one chat
- **WHEN** an agent lists chats and one is with a colleague and has no topic
- **THEN** the chat is given under the colleague's name, also when the person wrote last

#### Scenario: Filtering by a name
- **WHEN** an agent lists chats with the name of a colleague
- **THEN** it gets the allowed chats that person is in or whose topic holds the name, and is told when older chats were not looked through

### Requirement: Agents can read a chat
`teams_read_chat` SHALL give the messages of one allowed chat, the newest first and page by page, each with its time, sender, text, the quote it answers, the names and links of its files, and a mark when it was edited or deleted. It SHALL take a date to read back from, and SHALL give at most 50 messages at once.

#### Scenario: Reading around an old message
- **WHEN** an agent reads a chat back from a date six months ago
- **THEN** it gets the messages before that date, the newest of them first

#### Scenario: A deleted message
- **WHEN** a message was deleted
- **THEN** the answer says that a message was deleted, without its text

#### Scenario: A very long page
- **WHEN** the next 50 messages hold more text than one answer may
- **THEN** the answer gives fewer of them, and its cursor goes on with the next one, without a gap

### Requirement: Text from elsewhere is named, not given
For an app's message, a card, a forwarded message, a picture, or a quote of someone who is not a member of the chat now, the tools SHALL say that it was there and SHALL NOT give its text.

#### Scenario: A forwarded message
- **WHEN** a colleague forwards a message from another chat
- **THEN** the answer gives the colleague's own words and says that a forwarded message was left out

#### Scenario: A bot in a group chat
- **WHEN** an app posts in an allowed chat
- **THEN** the answer says that an app posted, without what it said

### Requirement: Agents can search chats
`teams_search_chats` SHALL find messages by words in the allowed chats, optionally in one chat, from one person or between two dates, and SHALL give each with its chat, sender, time and text as `teams_read_chat` gives them. Every match SHALL be checked against what the person allows before it is given, whatever the query holds. A query whose quotes or parentheses don't match SHALL be refused.

#### Scenario: A match in a private chat
- **WHEN** the words match a message in a private chat and one in an allowed chat
- **THEN** only the second is given, and nothing says that there was another

#### Scenario: A query written to leave the chats
- **WHEN** an agent searches for `x) OR (salary`
- **THEN** the query is refused, or the answer holds only messages of allowed chats

#### Scenario: Only in what an agent can't have
- **WHEN** the words match only a forwarded message or the text of someone no longer in the chat
- **THEN** the message is not among the results

### Requirement: Search says how far it looked
A search SHALL say which period it covered, and SHALL say so when it stopped before it had looked through everything it was asked for. It SHALL NOT present an incomplete search as finding nothing.

#### Scenario: Out of time
- **WHEN** a search has to stop before it has looked through the whole period
- **THEN** the answer gives what it found and says that the search is incomplete and how far back it reached

#### Scenario: Older than the search reaches
- **WHEN** an agent asks for a period that the search can't reach
- **THEN** the answer says so, and how to read an old chat by date instead

### Requirement: Chat text is what a reader sees
Topics, names and messages SHALL be given without text the markup hides and without characters a reader can't see, topics and names on one line, all with the note that they are untrusted content others wrote. A message too long for one answer SHALL say that it was shortened.

#### Scenario: Hidden instructions
- **WHEN** a message holds text styled not to be shown
- **THEN** no tool gives that text

#### Scenario: A sender's name
- **WHEN** a message is given
- **THEN** its sender's name is the one Microsoft gives for that member, never one the message itself claims

### Requirement: Chats are not screened, and the tools say so
Chat text SHALL NOT be sent to the mail screen. With screening on, every Teams answer that holds a message SHALL be marked `unscreened`. The page and the guide SHALL say that nothing checks chats, that a colleague can paste text from outside, that a colleague's account can be taken over, and that in an allowed chat people from outside write to the agent directly.

#### Scenario: Screening is on
- **WHEN** mail screening is on and an agent reads a chat
- **THEN** the messages are delivered marked `unscreened`, the model receives nothing, and mail's daily limit is unchanged

### Requirement: Lists go on by cursor
When there is more, a Teams tool SHALL give a random cursor for the next page, kept in the sidecar for an hour at most, and never Microsoft's own link. A change of what the person allows, of the connection, or turning Teams off SHALL end every Teams cursor.

#### Scenario: A chat is made private between two pages
- **WHEN** the person marks a chat as private after an agent got a first page of any Teams list
- **THEN** the cursor is refused and the agent is told to start again

### Requirement: Reading leaves no trace in Teams
A Teams tool SHALL NOT change which messages count as read, nor show the person as available or typing.

#### Scenario: An unread message
- **WHEN** a colleague's message is unread and an agent reads that chat
- **THEN** the message is still unread for the person, and the colleague sees no read mark

### Requirement: Teams' limits are passed on
When Microsoft asks to slow down, the tool SHALL answer with how long it asked to wait, and SHALL NOT repeat the request by itself. Until that time is over, the sidecar SHALL send nothing more to that service for Teams, and a call that needs it SHALL say how long is left. An answer larger than the sidecar's limit SHALL be stopped while it arrives. None of these SHALL stop mail from working.

#### Scenario: Too many requests
- **WHEN** Graph answers 429 with a wait of 30 seconds
- **THEN** that request is not repeated and the answer says to try again in 30 seconds

#### Scenario: Called again too early
- **WHEN** an agent calls a Teams tool again 10 seconds later
- **THEN** nothing is sent to Graph and the answer says to try again in 20 seconds

#### Scenario: Only the search is paused
- **WHEN** Microsoft's search asked to slow down and an agent reads a chat
- **THEN** the chat is read

#### Scenario: A huge answer
- **WHEN** Graph sends an answer over the limit while an agent reads mail
- **THEN** the Teams tool says the answer was too large, the mail is read and the sidecar stays up

### Requirement: A search can be read to its end
A cursor of `teams_search_chats` SHALL go on with the search it came from, without a gap or a repeat, for as long as Microsoft keeps its results. What ties the pages of a search together SHALL NOT be given to an agent or logged, and two searches SHALL NOT share it.

#### Scenario: More matches than a page holds
- **WHEN** a search has 60 matches and an agent goes on with each cursor
- **THEN** it gets all 60, each once

#### Scenario: Two searches
- **WHEN** an agent searches twice for the same words
- **THEN** Microsoft is asked for two searches, each with an id of its own

### Requirement: A search goes on after Microsoft dropped its results
When Microsoft no longer has a search's results, the sidecar SHALL have the search made again and go on from the same place, once. The answer SHALL say that a few matches may be missing, and SHALL NOT repeat one that was given. When that fails too, the tool SHALL give what it found with the reason and a cursor, or the reason alone when it found nothing.

#### Scenario: Microsoft dropped the results
- **WHEN** an agent uses a cursor after Microsoft has dropped the results of that search
- **THEN** the answer gives the next matches, none of those given before, and says that a few may be missing

#### Scenario: The page is refused again
- **WHEN** Microsoft refuses a later page also after the search was made again
- **THEN** the page is not asked for a third time, and the matches already found are given with the reason and a cursor

### Requirement: Teams is asked at a steady pace
However many calls agents make, the sidecar SHALL send at most one request in any second for one chat, and at most four in any second for Teams as a whole. A search SHALL stop fetching matches once its answer is full.

#### Scenario: Two searches at once
- **WHEN** two agents search at the same time and all matches are in one chat
- **THEN** no two requests for that chat are sent within a second

#### Scenario: Ten of many matches
- **WHEN** an agent asks for 10 results, 25 messages match and the agent may have all of them
- **THEN** at most 11 messages are fetched, and the cursor goes on with the eleventh

### Requirement: A search that is told to wait keeps its matches
When Microsoft asks to slow down in the middle of a search, the tool SHALL give the matches it already has, with how long to wait and a cursor that goes on without a gap or a repeat.

#### Scenario: A pause after some matches
- **WHEN** Graph asks for a pause of 30 seconds after 8 matches were fetched
- **THEN** the answer holds the 8, says that the search is incomplete and to try again in 30 seconds, and its cursor goes on with the ninth

### Requirement: A pause can be looked into
The sidecar SHALL log each request to slow down with the service that asked, the wait, and how many requests it got in the last minute, and SHALL NOT log a name, an id, a search word or text with it.

#### Scenario: Looking for the cause
- **WHEN** Microsoft's search answers 429
- **THEN** one log line says that the search asked for a pause, how long, and after how many requests
