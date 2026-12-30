# Design

## Decisions

### D1: One object keeps the pace
`TeamsPace` in `teams_pace.py`, one for the service. `turn(service, chat)` is awaited right before each request and returns when it may go; `pause(service, retry_after)` is called with a 429 or 503. The client, the search and the writer each call it at the one place where they send.

It is in memory only. A restart forgets a pause, and Microsoft then says so again.

### D2: The numbers
At most 1 request in any second for one chat, and 4 in any second for all of Teams, the search and the directory's names included. The first is Microsoft's documented limit for messages. The second is far below its limits for a whole organization (20 a second for one app, shared with everyone who uses Outlook on the web there); it is a guess at what is polite, and the log will show whether it is low enough.

The list of chats counts as a chat of its own: Microsoft allows one such request a second for a person.

They are limits on any second, not a fixed distance between requests, so a small call isn't slowed at all.

### D3: Graph and the search pause apart
Each has its own limits, so reading a chat still works while only the search is paused. A search needs both, and asks neither while one is paused.

The wait is the one Microsoft gives, at most a day. Without one that can be read it is 60 seconds. A second pause can make the first longer, never shorter. A request that was waiting for its turn when a pause began is not sent.

### D4: One match more than was asked for
A search still looks for one match more than the limit, as before, so that `more` is true only when there is one an agent can have. Saying `more` because rows are left would tell an agent about matches it can't have. So a search for 10 fetches 11 messages when all of them qualify, in groups of at most four, each no larger than what is still needed.

### D5: A search keeps its matches
A pause, like any other failure of a later request, ends the search with what the finished groups gave, the reason and a cursor to the first row of the group that failed. With nothing found it is an error, as today: the agent still has the cursor it came with.

The list of chats does the same, for a pause and for running out of time. Six pages with many large chats and people it doesn't know yet can take more than the 55 seconds of a call at this pace. What it learned of them is kept in memory, so the next call is faster. The person's page of chats shows one page at a time: it has nothing to keep, says why it can't be shown, and goes on from the same memory when it is reloaded.

### D6: Writing
A message waits for its turn before the check that the person allows it, so that nothing is awaited between that check and the request. During a pause it isn't sent, and the tool says that nothing was sent. The mark after a message waits a second, since it is for the same chat. If a pause began meanwhile it isn't sent, and the answer says that the chat may not show as unread.

### D7: Calls wait longer for each other
Two tool calls of Teams and Planner run at once (`GRAPH_CALLS_AT_ONCE`), so two long Teams searches can hold up a Planner call for longer than before. It is accepted: the memory limit needs it, and a search stops by itself.

## Results on a real account

On 2026-12-30, with the built sidecar, the person reported that searching Teams works. The log since the deploy held no pause, by Graph or by Microsoft's search.

Later that day, after more searches, one of them read to its third page and one gone on with after a longer wait, the log still held no pause, and the person reported that it works. So four requests a second was low enough for ordinary use by one person. How many searches were made was not noted, and many agents searching at once was not tried.

## Not known

- Which of the two asked for the pause that was seen: it was not logged.
- Whether four requests a second is low enough when many agents search at once. A pause would be logged with the service that asked.
