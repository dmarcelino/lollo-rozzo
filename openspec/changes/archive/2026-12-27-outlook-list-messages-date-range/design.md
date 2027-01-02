# Design

## Context

See proposal.md for why.

- **Today's request:** `list_messages` asks Outlook REST v2.0 for `GET {root}/MailFolders/{folder}/messages` with `$top` and `$orderby=ReceivedDateTime desc`, plus the expanded headers when screening is on (`outlook_client.py`).
- **Today's answer:** the tool returns the summaries and drops the rest of Outlook's answer, `@odata.nextLink` included (`mcp_tools.py`).
- **The cap:** `_top` clamps the limit to `MAX_PAGE` (`config.py`, 50), for the four list tools.
- **Screening a list:** each message goes to the mail screen 4 at a time, within the list's 60 seconds. What isn't done by then comes back `pending` (`gate.py`: `SCREEN_AT_ONCE`, `LIST_WAIT_SECONDS`, `MAX_WAITING` 200).
- **Prior art:** outlook-access, which this sidecar's REST client follows, already filters a mail list on `ReceivedDateTime` against REST v2.0 (`list-mail --since/--until`, `src/http/filter-builder.ts`).

## Goals / Non-Goals

**Goals:**
- An agent reaches any period of a folder, 100 messages at a time, with nothing taken from it into the query as text.

**Non-Goals:**
- A page cursor. An agent goes further back with `before`, not with Outlook's next link.
- A date range on `search_messages`. Exchange doesn't combine `$search` with `$filter` on messages.
- Changing how a list is screened, its time budget, or the mail screen's daily limit.

## Decisions

- **Filter on the server with `$filter` on `ReceivedDateTime`, ordered by the same property.**
  - The query is `ReceivedDateTime ge <since> and ReceivedDateTime lt <before>`, or one half alone, next to the existing `$orderby=ReceivedDateTime desc`.
  - Exchange asks that a property in `$orderby` also be in `$filter`; here they are the same one.
  - This is what outlook-access does.
  - Rejected: fetching pages and filtering in the sidecar. Reaching a month back could mean thousands of messages through Outlook's per-mailbox limits, and screening isn't free.
- **The range is parsed, then written back.**
  - `since` and `before` are parsed with `datetime.fromisoformat`, which takes a date, a date-time, `Z` and offsets.
  - A naive value is taken as UTC, then each is converted to UTC and written as `YYYY-MM-DDTHH:MM:SSZ`.
  - The filter is built only from those datetimes, so an agent's text never reaches the query. The OData filter can't be broken out of, the same care `search_messages` takes with its phrase.
  - A value that doesn't parse, or `before <= since`, is refused before any request.
- **Named `since` and `before`.**
  - `before` says by its name that the end is left out, so the oldest message's time can be passed back as is to go further.
  - `list_events`' `start` and `end` are required and mean an event window, a different thing.
  - Rejected: `until`, which reads as inclusive.
- **`more` comes from Outlook's `@odata.nextLink`.**
  - The client already reads it for `_get_pages`. `list_messages` returns it to the tool, which answers `more: true` when it is there.
  - Rejected: asking for `limit + 1` messages. With screening on, the extra one would still be fetched with its headers.
  - Rejected: handing the next link to agents as a cursor. A URL from Microsoft would come back from an agent, and the sidecar would have to check it again. The link stays inside the sidecar.
- **`MAX_PAGE` becomes 100, for all four list tools.**
  - It is one constant, and the proposal raises it as such.
  - Exchange takes `$top` up to about 1000 (outlook-access's research), and `calendar_view_all` already asks for 100.
  - Defaults stay at 20 (mail) and 25 (events, tasks), so a call that doesn't ask for more costs the same as today.
- **Tool descriptions say what an agent needs:** the range's format, that a value without an offset is UTC, that `before` is left out, and how to go further back with `more`. The descriptions are the agents' only documentation.

## Risks / Trade-offs

- [Messages received in the same second as the oldest one returned can be skipped when going further back with `before`] → Rare: received times carry seconds, and it takes several messages in one second at a page boundary. The description says to use the oldest time. An agent that needs every one can narrow the range instead.
- [A tenant or folder where Exchange refuses `$filter` with `$orderby` (for example as an inefficient filter)] → The error reaches the agent as any Outlook error does. A task tries the range on a real mailbox (alfred's) before the change is done.
- [A list of 100 with screening on] →
  - It can send up to 100 messages to the mail screen, and a local or slow model won't judge them all in the list's 60 seconds. The rest come back `pending`, as the design already allows, and a later list finds their verdicts.
  - The daily model limit (500 by default) runs out sooner if agents ask for 100 at a time.
  - Once it has run out, new mail reaches agents `unscreened` until the next day, and only the fixed checks still withhold. Ordinary use can get there: an agent asked to go through months of mail lists 100 at a time, and each list reaches mail never checked before. An attacker needs an agent already steered to do it on purpose. Accepted (code review, 2026-12-27): screening is detection and lets mail through when it fails, as decided; a guard that stops long or ranged lists from starting new checks once part of the limit is spent would be its own change to outlook/mail-screening. Operators are told to raise the limit if people read far back.
  - Defaults stay at 20, and `docs/outlook.md`'s screening note gains a line on it.
- [An agent thinking in the person's time zone gives a range without an offset] → It is read as UTC, as the description says, and is off by the person's offset at each end. Received times in answers are UTC too, so the two agree.

## Migration Plan

None: new optional parameters and a higher cap. Callers that pass neither get today's answer plus `more`. Rolling back is the previous dev build.

## Decisions during implementation

- **A fraction of a second is rounded up, on both ends.** Received times are whole seconds, so `t >= 10:00:00.5` and `t >= 10:00:01` hold for the same messages, as do `t < 10:00:00.5` and `t < 10:00:01`. Cutting the fraction off instead would drop a message received at 10:00:00 from `before` 10:00:00.5. The filter stays `YYYY-MM-DDTHH:MM:SSZ`, as specified.
- **An empty `since` or `before` means not given**, as an empty `folder` or `mailbox` does: agents often pass `""` for a parameter they don't use.
- **The mail level is checked before the range is read.** With mail off, a call with a bad range gets the level's refusal, as without a range. Neither reaches Outlook.
- **A value at the very edge of the calendar that can't be turned into UTC** (`0001-01-01T00:00:00+01:00`) is refused as not a date: it is one Python can parse but not convert.
- **`more` is on `list_messages` only**, as the spec says. `search_messages` keeps its answer as it was.
- **The fake Outlook now behaves as Exchange does for a mailbox of `put()` messages:** it honours the received-date `$filter` (and fails a test that sends any other filter), orders by `ReceivedDateTime` when asked, and sends a next link when more rows than `$top` remain. No existing test depended on the old order or on the absence of the link.
- **`docs/outlook.md`'s screening note gained a sentence**, besides the new line under "Using it": the Risks section above says it should, for the daily limit.
- **The description tells agents how not to miss a second's messages** (from the code review). Going further back with `before` set to the oldest received time skips the messages of that second that did not fit on the page, as the first risk above says, and agents read only the description. It now says to list that one second with `since` set to the time and `before` one second later. Telling them to pass the oldest time plus one second instead would never move on when more than `limit` messages share a second.

## Checked on a real mailbox (task 3.2, 2026-12-27)

An agent listed a connected inbox through the `outlook` MCP server on a dev build, with a limit of 100. It reported only counts, received times and yes/no answers.

- **Exchange accepts the filter with the order.** No call was refused, for a whole month about a month back and for a single day in it.
- **The received times fall in the range,** on every page, newest first.
- **`more` matches when it is true.** The month's first page said `more`, and its cursor (`outlook-mail-cursor-paging`) gave a further full page. The agent followed 12 cursors: each page was full and in order, and no id came twice. It stopped there, with `more` still true, so the end of the month's list was not reached.
- **`more` matches when it is false.** The single day ended on its second page. A list of the same day with `before` set to the oldest received time then gave nothing.
