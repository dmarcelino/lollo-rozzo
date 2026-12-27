# Proposal

## Why

An agent can't read past the first page of a mail search: `search_messages` returns at most 100 messages and doesn't say whether there are more. `list_messages` can go further back with dates, but it takes an extra call to get the messages of a page's last second, and it can't get all of them when more than 100 share that second. Outlook already gives a link to the next page; agents have no way to ask for it.

A page of 100 also doesn't reach the agent. Lettuce's `mcp_call` cuts a tool's answer at 30,000 characters, and 100 messages take 50,000 to 90,000. The cut takes the end: most of the messages, then `more` and the `cursor`. The first try on a real mailbox (2026-12-27) ran into it.

## What Changes

- `list_messages` and `search_messages` take an optional `cursor` and return the next page of the list or search it came from.
- When there is a further page, their answers hold `more: true` and a `cursor` for it. `search_messages` gains both; `list_messages` already says `more`.
- A cursor is a random id. Outlook's link stays in the sidecar, which keeps it in memory for an hour at most.
- A cursor continues the call it came from: the same folder or query, range, mailbox and page size. An agent may leave those arguments out or repeat them. A different value is refused, not ignored.
- A cursor stops working when the person disconnects or signs in again, when screening is switched on or off, and when the service restarts. The agent is told to start the list or search again.
- Every page is checked like a first call: the mail level, the listed shared mailboxes and screening.
- `search_messages`' `query` becomes optional, because a cursor stands in for it. A call with neither is refused.
- **A page holds at most 30 messages**, down from 100, for `list_messages` and `search_messages`, so that a full page fits in one answer. The cursor makes up for the smaller page.
- **A list shows at most 3 recipients of a message**, and `moreRecipients` says how many it left out. `read_message` still gives them all.
- `list_events` returns at most 30 events, with at most 3 attendees each and `moreAttendees`; `read_event` still gives them all. `list_tasks` returns at most 50 tasks. Neither gets a cursor.
- The date range stays, as the way to jump to a period. The advice in `list_messages`' description on fetching the last second again is replaced by the cursor.

Not changing: the default limits (20 for mail, 25 for events and tasks), the policy, or how mail is screened.

## Capabilities

### New Capabilities
- `outlook/mail-paging`: how an agent goes through a mail list or search page by page: the cursor, what it continues, when it stops working, and the checks each page passes.

### Modified Capabilities
- `outlook/mail-listing`: the caps go from 100 to 30 (mail and events) and 50 (tasks), a list shows at most 3 recipients or attendees of an item, and a full page has to fit in what Lettuce passes on.

## Impact

- **Builds on** `outlook-list-messages-date-range`, archived on 2026-12-27, whose spec `outlook/mail-listing` this changes.
- `outlook/src/lollo_outlook/`: a new small module that keeps the cursors, `outlook_client.py` (fetching a page by its link), `mcp_tools.py` (the two tools, the summaries), `config.py` (a cap per kind of item), `service.py` (dropping the cursors with the connection).
- Tests: `outlook/tests/` (the cursors, the tools, screening), and the fake Outlook in `conftest.py`, which has to serve the page its next link names.
- Docs: `outlook/README.md` (Files, Rules, Upstream seams), `outlook/DESIGN.md`'s tool list, `docs/outlook.md`, and the Outlook row of CONTRIBUTING.md's upstream seams (Lettuce's 30,000 characters).
- Mail screening: paging makes it easier to list much mail never checked before, which uses the mail screen's daily limit. See design.md's risks.
- No change to stored data, lolloctl, Compose, networks or other services.
