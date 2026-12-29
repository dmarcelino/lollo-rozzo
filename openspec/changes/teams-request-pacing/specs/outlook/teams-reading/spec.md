# teams-reading Specification

## MODIFIED Requirements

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

## ADDED Requirements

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
