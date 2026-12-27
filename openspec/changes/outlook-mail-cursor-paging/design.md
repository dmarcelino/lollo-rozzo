# Design

## Context

See proposal.md for why.

- **Outlook's link:** a partial answer holds `@odata.nextLink`, the full address of the next page with the query, filter, page size and expanded headers in it. Microsoft says to use it as given and not take it apart (Graph's "List messages").
- **What the sidecar does with it today:** `_get_pages` follows it for free time and task lists. `list_messages` turns it into `more` (`_more` in `mcp_tools.py`), and `search_messages` drops it.
- **The guard already there:** `_send` refuses any address that isn't Outlook's API host over HTTPS, so the token can't follow a link elsewhere.
- **Which connection:** `SessionStore.connection` counts every sign-in and disconnect. A token renewal keeps the number.
- **The MCP endpoint keeps no session** (`stateless_http=True`), and the service is one process with one event loop.
- **Screening asks for more:** with the switch on, a list is fetched with the transport headers expanded, which the sender check reads. That choice is part of the link.

## Goals / Non-Goals

**Goals:**
- Past the first page with one short argument that an agent can copy without mistakes.
- Nothing an agent sends ends up in an address the sidecar fetches.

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
  - Rejected: a cursor of our own made of the last received time and the ids already seen. It would not shift when mail arrives, but it can't page a search and fails with more than 100 messages in a second.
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
- [A model without the cursor in its context any more can't go on] → It starts again, or jumps with `before`.

## Migration Plan

None. The new argument is optional, and callers that don't use it get today's answers plus `cursor`, and `more` on searches. Nothing is stored. Rolling back is the previous dev build.

## Decisions during implementation

- **The store counts its clears, and a page got across one is not kept.** A call can still be waiting for Outlook or the mail screen when the person disconnects, signs in or switches screening. Its answer then carries a cursor that is refused like any other that doesn't hold, and its link is not kept. Without this, a link of the earlier account would stay in memory for up to an hour, although the connection check would refuse it.
- **Switching screening clears the store too,** besides the headers check. The spec refuses a cursor from before a switch. Switched on and back off, the headers choice is the same again, so that check alone would let it through.
- **Whether the store clears depends on a change of the switch.** Saving the same value again keeps the cursors.
- **The cursor's hour runs on the wall clock** (`time.time`), as the token's expiry does.
- **A bad argument has its own exception, `BadArgument`,** next to `Denied`. It covers a refused cursor, a repeated argument that differs, a missing query and the date errors of `outlook-list-messages-date-range`, whose texts stay as they were.
- **A search of only spaces counts as no query** and is refused. Before, it was sent to Outlook as an empty phrase.
