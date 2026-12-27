# Design

## Context

See proposal.md for why.

- **Outlook's link:** a partial answer holds `@odata.nextLink`, the full address of the next page with the query, filter, page size and expanded headers in it. Microsoft says to use it as given and not take it apart (Graph's "List messages").
- **What the sidecar does with it today:** `_get_pages` follows it for free time and task lists. `list_messages` turns it into `more` (`_more` in `mcp_tools.py`), and `search_messages` drops it.
- **The guard already there:** `_send` refuses any address that isn't Outlook's API host over HTTPS, so the token can't follow a link elsewhere.
- **Which connection:** `SessionStore.connection` counts every sign-in and disconnect. A token renewal keeps the number.
- **The MCP endpoint keeps no session** (`stateless_http=True`), and the service is one process with one event loop.
- **Lettuce cuts a long answer:** its MCP bridge passes on the first 30,000 characters of a tool's text (`MAX_TOOL_TEXT`, `bff/src/internal-tools/types.ts`) and adds a note to ask for a smaller page. The `mcp-servers` skill's wrapper doesn't cut, but agents are told to prefer `mcp_call`.
- **Screening asks for more:** with the switch on, a list is fetched with the transport headers expanded, which the sender check reads. That choice is part of the link.

## Goals / Non-Goals

**Goals:**
- Past the first page with one short argument that an agent can copy without mistakes.
- Nothing an agent sends ends up in an address the sidecar fetches.
- A full page of ordinary mail reaches the agent whole, its `more` and `cursor` included.

**Non-Goals:**
- Cursors for `list_events` and `list_tasks`. The way they are kept should allow it later.
- Cursors that survive a restart.
- A stable picture of a mailbox that changes between pages.

## Decisions

- **The cursor is a random id; the link stays in memory.**
  - `secrets.token_urlsafe(16)`, looked up in a small store in a new module, `paging.py`.
  - This replaces the decision in `outlook-list-messages-date-range` against a cursor. That one turned down handing out Outlook's link itself, which still doesn't happen.
  - Rejected: a sealed cursor that carries the link, with nothing to store. It would be hundreds of characters for a model to copy, and one wrong character breaks it.
  - Rejected: a `skip` number. Mail that arrives or moves between calls shifts it, Microsoft says not to take its value out of a link, and whether it works for a search is not known.
  - Rejected: a cursor of our own made of the last received time and the ids already seen. It would not shift when mail arrives, but it can't page a search and fails when more messages than a page holds share a second.
- **What the store keeps for each cursor:** the link, the tool's name, the connection number, whether headers were asked for, the first call's arguments as they were read (folder or query, range, mailbox, page size), the links already followed, and when it expires.
- **Limits: one hour, 200 cursors.** An hour covers an agent's turn with an approval in it. Past 200, the oldest goes first. A lookup drops what has expired. A restart loses all of them, and the agent starts again.
- **A cursor can be used again** until it expires. An agent whose call timed out can repeat it.
- **One refusal for every cursor that doesn't hold.** Unknown, expired, another tool's, another connection's, or screening switched since: all answer "this cursor is not known or no longer valid; start again without it". The agent does the same thing in each case.
- **Screening switched between pages refuses the cursor.** The link was made with or without the headers, so a page would come without what the sender check needs, or with what nobody asked for. Changing the link by hand is what Microsoft says not to do.
- **The order of the checks** in a call with a cursor:
  1. the mail level;
  2. the cursor, against the store, the tool, the connection and the switch;
  3. the other arguments against the kept ones;
  4. the kept mailbox against the listed shared mailboxes;
  5. the request, with the kept mailbox as the anchor.
- **Arguments are compared after they are read,** so `2026-12-01` and `2026-12-01T00:00:00Z` are the same, and an empty value counts as left out. A different one is refused by name. Ignoring it would give an agent the wrong period without a word.
- **`limit` gets no default in the schema** and is read as 20 when left out. That way the tool can tell a repeated limit from one never given.
- **The links already followed travel with the cursor.** Someone reported to Microsoft that the last link of a mail list pointed back to the start instead of being absent. If a next link is one already followed, the answer says `more` false. A link back to the very first page is noticed one round later, because the first call had no link: that page can come twice, and then paging ends.
- **The client gets one new method,** which fetches a page by its link through `_send`, with the mailbox's anchor, and maps the headers as the first call does. The host check there stays the only gate for the address.
- **Disconnecting or signing in clears the store,** besides the connection check. A link holds search words and addresses, and there is no reason to keep them.
- **At most 30 messages a page, with at most 3 recipients each.**
  - Measured on made-up mail through the tools' own summaries, with screening on, previews at their full 255 characters and ids of 152 characters:

    | Recipients shown | 25 messages | 30 | 50 |
    |---|---|---|---|
    | 1 | 19,000 | 22,700 | 37,700 |
    | 3 | 21,000 | 25,100 | 41,700 |
    | 5 | 23,000 | 27,500 | 45,700 |
    | 8 | 26,000 | 31,100 | 51,700 |

  - With 3 shown and the count of the rest, a page of 30 is about 26,000 characters. That leaves some 130 a message for longer subjects, addresses and ids.
  - Without a limit on recipients no page size is safe: one email to 200 people adds about 8,000 characters.
  - The count is `moreRecipients`, there only when some were left out. `to` keeps Outlook's order. `read_message` gives every recipient, so nothing is out of reach.
  - Rejected: back to 50, the cap before `outlook-list-messages-date-range`. It is cut too, unless the mail is short.
  - Rejected: 100 with `more` and `cursor` ahead of the messages. The next page starts after the 100th message, so the ones that were cut would be skipped without a word.
  - Rejected: filling a page up to 30,000 characters. Outlook's link goes on after the whole page, so the cursor would have to keep the messages left over.
- **Events: at most 30, with at most 3 attendees each and `moreAttendees`. Tasks: at most 50.**
  - They shared mail's cap of 100 and are cut in the same way. 25 events, the default, with 20 attendees each take 34,000 characters. 30 with 3 attendees take about 20,000, and 50 tasks 17,400.
  - Neither has a cursor. For events an agent asks for a shorter window, and the description says so. Tasks go back to the 50 they had.
- **A test holds the size,** so a new field in a summary can't use up the room unnoticed. The figure is Lettuce's and can change with an upgrade, so it goes in the upstream seams.
- **Descriptions carry the instructions:** follow `cursor` while `more` is true, give it alone, and start again when it is refused. `list_messages` loses its advice on the last second.

## Risks / Trade-offs

- [Mail arrives, moves or is deleted between pages] → Outlook's links may count by position, so a message can come twice or be missed. The description says so. In a range with a `before` in the past, new mail can't shift the pages.
- [It isn't tested whether Outlook REST v2.0 pages a search this way] → Its reference documents paging and says a search gives at most 250 results. The last task tries both tools on a real mailbox and records what comes back. If Outlook gives no link for a search, `more` is false, as it would be at the end.
- [`more` false on a search can mean Outlook's own limit, not that nothing else matches] → The description says so, and tells the agent to narrow the search.
- [With screening on, paging uses the mail screen's daily limit faster (500 by default). Past it, mail reaches agents `unscreened` until the next day] →
  - This is the trade-off accepted for the date range on 2026-12-27: screening is detection and lets mail through when it fails. Paging widens it, because a search can now be read to its end too.
  - `docs/outlook.md` already tells operators to raise the limit when people read far back. It will name paging as well.
  - A guard on how much of the limit lists may use would be its own change to `outlook/mail-screening`.
- [A page may hold fewer messages than the page size, or none, with `more` true] → The agent goes on while `more` is true, not until a page is short.
- [A page of unusually long subjects or addresses still passes 30,000 characters; a subject may be 1,000] → Lettuce says that it cut the answer and to ask for a smaller page, and the agent repeats the call with a lower `limit`. A whole page of those is unlikely.
- [Smaller pages mean more calls to go through the same mail] → Each is lighter on the model's context and on the list's 60 seconds of screening. The number of messages screened stays the same.
- [An agent looking for who else got a message sees only 3 in a list] → `moreRecipients` says there are more, and the description points to `read_message`.
- [`list_events` has no `more`, so 30 events can be all of them or not] → As before with 100. The description says to shorten the window when a list is as long as its limit.
- [A model without the cursor in its context any more can't go on] → It starts again, or jumps with `before`.

## Migration Plan

None. The new argument is optional, and callers that don't use it get today's answers plus `cursor`, and `more` on searches. A `limit` above the new caps is taken as the cap, as before. Nothing is stored. Rolling back is the previous dev build.

## Decisions during implementation

- **The store counts its clears, and a page got across one is not kept.** A call can still be waiting for Outlook or the mail screen when the person disconnects, signs in or switches screening. Its answer then carries a cursor that is refused like any other that doesn't hold, and its link is not kept. Without this, a link of the earlier account would stay in memory for up to an hour, although the connection check would refuse it.
- **Switching screening clears the store too,** besides the headers check. The spec refuses a cursor from before a switch. Switched on and back off, the headers choice is the same again, so that check alone would let it through.
- **Whether the store clears depends on a change of the switch.** Saving the same value again keeps the cursors.
- **The cursor's hour runs on the wall clock** (`time.time`), as the token's expiry does.
- **A bad argument has its own exception, `BadArgument`,** next to `Denied`. It covers a refused cursor, a repeated argument that differs, a missing query and the date errors of `outlook-list-messages-date-range`, whose texts stay as they were.
- **A search of only spaces counts as no query** and is refused. Before, it was sent to Outlook as an empty phrase.
- **`moreRecipients` and `moreAttendees` count only people with an address,** because `read_message` and `read_event` leave out the others too. So the 3 shown and the count add up to what the reading tool gives.
- **The checks before a change or a send never use a summary.** They read Outlook's own list, so the limit of 3 can't hide anyone from them. A test covers a fourth attendee.
- **The measured size is a little above the table's.** `test_answer_size.py` gets about 27,200 characters for 30 messages, with `moreRecipients`, `more` and the `cursor` in the answer, and about 22,200 for 30 events. That leaves about 90 characters a message for longer fields, not 130.
- **A full list of tasks is measured too,** though only mail and events have a scenario: the requirement speaks of any tool's answer.
- **`list_tasks` says that a list as long as its limit may not be all of it,** as `list_events` does. The lower cap makes that more likely, and there is no cursor for tasks.
- **The client's own test still pages by 100.** The cap belongs to the tools, and the client takes any page size.

## Checked on a real mailbox (task 4.2, 2026-12-27)

First with pages of 100, before the cap went to 30: an agent followed 12 cursors of a list with a range. The pages followed on in order and no id came twice, but `mcp_call` cut them at 30,000 characters.

Then with pages of 30, on a dev build, with a script that only read and printed counts, lengths and yes/no answers:

| | Pages | Ended by itself | Longest page |
|---|---|---|---|
| A list | 3 of 30 | no, stopped after 3 | 24,336 characters |
| A list with a range | 3 of 30 | no, stopped after 3 | 23,545 |
| A search | 9 of 30 and one of 5 | yes, after 275 messages | 24,495 |

- **Outlook gives a next link for all three.** The pages followed on, newest first, no id came twice, and the list with a range held nothing outside it.
- **No page reaches the cut.** The longest leaves about 5,500 characters. An id is 152 characters, as the size test assumes.
- **A search went past the 250 results in Microsoft's reference.** Whether it ended at 275 because nothing else matched or at a limit of Outlook's is not known, so `more` false on a search still doesn't prove that nothing else matches.
- **The size of an attachment comes without its content.** One under 1 MB was downloaded, and one over 8 MB was refused for its size. Outlook's size was 248 bytes above the content's.
- **Not through `mcp_call`, as the task says:** the script called the sidecar's `/mcp` from the app-server. It measured the answer's text as Lettuce's `capText` does (`text.length`, cut above 30,000), so the cut is worked out, not seen.
- **No message carried a `screen` label,** so this says nothing about later pages with screening on. `screen-outlook-mail` checks that (its task 8.1).
