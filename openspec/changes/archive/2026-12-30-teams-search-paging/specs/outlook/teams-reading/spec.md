# teams-reading Specification

## ADDED Requirements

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
