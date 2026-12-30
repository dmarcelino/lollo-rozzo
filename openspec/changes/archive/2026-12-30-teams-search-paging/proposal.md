# Proposal

## Why

An agent that searches the person's Teams chats gets the first page and then an error: Microsoft answers the second with HTTP 400. A search with more than 25 matches can't be read to its end.

The cause is known now. Microsoft keeps the results of a search under the id the request gives it (`cvid`), and later pages are read from there. The sidecar sent a new id with every page, so Microsoft had no results to go on from.

## What Changes

- All pages of one search carry **one id**, also those an agent asks for later with a cursor.
- When Microsoft no longer has the results, the sidecar has the search **made again and goes on once**, and says that a few matches may be missing.
- The explanation that `outlook/README.md` and a comment give for the 400 (pages that started at an uneven row) is wrong and is corrected. A refusal's log line also says which row was asked for.

### Not in this change

- How many requests a search makes, and how fast: `teams-request-pacing`.
- How long Microsoft keeps results. It isn't documented and was not measured.

## Capabilities

### Modified Capabilities
- `outlook/teams-reading`: a cursor goes on with the same search, also after Microsoft dropped its results, and the answer says so.

## Impact

- **Code:** `outlook/src/lollo_outlook/teams_search.py` and `teams_tools.py`, and their tests.
- **Stack:** nothing: no container, network, volume, secret, setting or tool argument changes.
- **Privacy:** Microsoft can tell which pages belong to one search, as it can for its own apps. The id is random, new for each search, and never given to an agent or logged.
