# Proposal

## Why

On a real account, Microsoft asked an agent's Teams search to slow down. The agent had done nothing unusual: one ordinary search makes the burst.

- A search for 10 results fetches all 25 matches of Microsoft's page, each with a request of its own, throws 15 away, and fetches those again for the next cursor.
- Up to four requests run at once, as fast as they are answered. [Microsoft's limit](https://learn.microsoft.com/en-us/graph/throttling-limits) for messages is one request a second for one chat.
- A pause that Microsoft asks for reaches the agent as text only. If the agent calls again at once, the request goes out, and [counts too](https://learn.microsoft.com/en-us/graph/throttling).
- When the pause comes while matches are fetched, the agent loses those already found, and starts again.

With `teams-search-paging`, agents will read further, and so ask more.

## What Changes

- **A pause is kept.** After Microsoft asked to slow down, nothing is sent to that service until the wait is over. A call says how long is left.
- **Only what is needed is fetched:** matches come in small groups, in order, until the answer is full.
- **Requests are paced:** at most one a second for one chat, and four a second for all of Teams.
- **What was found is kept** when a pause comes in the middle of a search, with a cursor.
- **The tools say how to ask for less:** narrow a search, run one at a time, and wait when told to.
- **A pause is logged:** which service asked, for how long, and how many requests it got in the last minute.

### Not in this change

- Mail, SharePoint and Planner. Planner has limits of its own at Microsoft, and its own client.
- Bundling requests (`$batch`): Microsoft counts each one, and it would need a `POST`.
- Keeping fetched messages for the next page. They would have to be checked again anyway, and stay in memory longer.
- A daily or hourly budget for agents. The pace already bounds what they can send.

## Capabilities

### Modified Capabilities
- `outlook/teams-reading`: Teams' limits are kept by the sidecar, not only passed on, and a search that is told to wait keeps its matches.
- `outlook/teams-self-messages`: a message is not sent during a pause.

## Impact

- **Code:** a new `teams_pace.py`, used by the Teams client, the search and the writer; `teams_tools.py`.
- **Speed:** 10 matches from one chat take about 10 seconds. A large search ends with a cursor more often.
- **The person's page of chats** uses the same client, so it is paced and paused too.
- **Stack:** no container, network, volume, secret or setting changes.
