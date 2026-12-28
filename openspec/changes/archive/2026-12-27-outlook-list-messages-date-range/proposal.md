# Proposal

## Why

An agent can only see the newest 50 messages of a folder. `list_messages` takes a limit, capped at 50, and nothing else: no date range and no way to page. On a busy inbox that covers a few days, so asked about something two weeks old, an agent says it can't see it. Search doesn't fill the gap: it has the same cap and no dates.

## What Changes

- `list_messages` takes an optional date range on when a message was received: `since` (included) and `before` (left out). Either may be given alone. The list stays newest first and up to `limit`.
- A value that isn't a valid date, or a range that ends before it starts, is refused with an answer that says why. Outlook is not called.
- The answer says when the folder holds more messages in the range than the list returned (`more`). An agent goes further back by calling again with `before` set to the oldest message's received time.
- The tools' page cap (`MAX_PAGE`) goes from 50 to 100. It is shared, so the most a call can return rises to 100 for `list_messages`, `search_messages`, `list_events` and `list_tasks`. Each tool's default `limit` stays as it is (20 or 25).
- Shared mailboxes work the same: the range applies to a listed shared mailbox's folder as to the person's own.

Not changing: `search_messages` gets no date range, and no other tool changes. With screening on, listed mail is screened as it is today.

## Capabilities

### New Capabilities
- `outlook/mail-listing`: how agents list mail in a folder of the connected or a shared mailbox: order, the limit and its cap, the received-date range, and saying when there is more.

### Modified Capabilities
None. Outlook's tools are not yet in a main spec.

## Impact

- `outlook/src/lollo_outlook/config.py`: `MAX_PAGE` 100.
- `outlook/src/lollo_outlook/mcp_tools.py`: `list_messages`' parameters, their checks, its description and the `more` field.
- `outlook/src/lollo_outlook/outlook_client.py`: `list_messages` sends a `$filter` on `ReceivedDateTime` with the range, and reports whether Outlook has a next page.
- Tests: `outlook/tests/test_client.py` (the query sent), a tool-level test for the range, refusals and `more`, and the cap at 100. The fake Outlook in `outlook/tests/conftest.py` may need to honour the filter and send a next link.
- Docs: `outlook/DESIGN.md`'s tool list, which lacks `list_messages`, and `docs/outlook.md` if it describes what agents can list.
- Mail screening: a list of 100 can send up to 100 messages to the mail screen, against the same 60-second list budget and daily model limit. Items not screened in time come back `pending`, as today.
- No change to the policy, levels, the stored data, lolloctl, Compose or other services.
