# Tasks

## 1. The cap

- [x] 1.1 Set `MAX_PAGE` to 100 in `outlook/src/lollo_outlook/config.py`, leaving each tool's default `limit` as it is. Verify with a test in `outlook/tests/test_enforcement.py` or `test_gate.py` that `list_messages` and `list_events` with a limit of 150 ask Outlook for `$top=100`, and that `test_long_lists_are_read_off_the_event_loop` (`test_readable_text.py`) passes with 100 messages at a limit of 100.

## 2. The range and `more`

- [x] 2.1 In `outlook/src/lollo_outlook/outlook_client.py`, give `list_messages` optional `since` and `before` (UTC datetimes) and send `$filter=ReceivedDateTime ge <since> and ReceivedDateTime lt <before>`, or one half alone, written as `YYYY-MM-DDTHH:MM:SSZ` next to the existing `$orderby`. Send no `$filter` when neither is given. Verify with `outlook/tests/test_client.py`: the exact `$filter` for both, each alone and neither, for the own mailbox and a shared one.
- [x] 2.2 In `outlook/src/lollo_outlook/mcp_tools.py`, add `since` and `before` to `list_messages`:
  - parse each with `datetime.fromisoformat`, taking a naive value as UTC, and convert to UTC;
  - refuse, before any request, a value that doesn't parse (naming the parameter and the expected format) and a `before` not after `since`;
  - return `more` from the presence of `@odata.nextLink` in Outlook's answer;
  - say in the description: the format, UTC without an offset, `before` left out, and going further back with `before` set to the oldest message's received time when `more` is true.

  Verify with tool-level tests for each scenario in `specs/outlook/mail-listing/spec.md`: a month, only `before`, an offset, a shared mailbox, not a date, an empty range (no request reaches the fake Outlook), `more` true and false (the fake's `next_link`), and going further back. Extend the fake in `outlook/tests/conftest.py` to honour `ReceivedDateTime` in `$filter` if a test needs it.
- [x] 2.3 Check that the range changes nothing about access or screening. Verify with tests: mail off refuses a ranged list, and with screening on a stranger's flagged email in a ranged list is withheld (`test_gate.py`'s helpers).
- [x] 2.4 Document the tool:
  - add `list_messages` with its range to `outlook/DESIGN.md`'s mail tool list;
  - add one line to `docs/outlook.md` saying agents can list a folder by received date, up to 100 at a time, and that with screening on a larger list costs more model calls and may come back partly `pending`.

  Verify with `node scripts/check-doc-links.mjs`.

## 3. Checks

- [x] 3.1 Run `tests/run-sidecar.sh outlook` on the `lollotest` VM, `node scripts/check-doc-links.mjs` and `openspec validate outlook-list-messages-date-range --strict`, and confirm all pass.
- [ ] 3.2 With the change deployed as a dev build, list alfred's connected inbox through the `outlook` MCP server with a `since`/`before` range a month back and a limit of 100. Confirm Exchange accepts the filter with the order, the received times fall in the range, and `more` matches. If Exchange refuses it, record the error in design.md and stop for a decision.
