# Tasks

## 1. Seeing reminders

- [x] 1.1 In `outlook/src/lollo_outlook/mcp_tools.py`, add `reminderMinutes` to `_event_summary` for events whose text is shown: Outlook's minutes when `isReminderOn` is true, else `null`. Leave it out of an event without its text. Verify with tool-level tests through the fake Outlook: on at 15, on at 0, off with 15 still held, for both `list_events` and `read_event`; and, with `test_gate.py`'s helpers, that a withheld invitation's answer has no `reminderMinutes`.
- [x] 1.2 Say in `list_events`' and `read_event`'s descriptions what `reminderMinutes` means, and add it to `outlook/DESIGN.md`'s calendar tool list. Verify with `node scripts/check-doc-links.mjs`.

## 2. Setting reminders

- [x] 2.1 In `mcp_tools.py`, add one helper that reads `reminder`: nothing for not given or empty, `isReminderOn: false` for `"off"`, `isReminderOn: true` with `reminderMinutesBeforeStart` for a whole number from 0 to 40320 (digits in a string included), and an error naming `reminder` and the values expected for anything else, `true` and `false` included. Verify with unit tests for each case and both ends of the range.
- [x] 2.2 Add `reminder` to `create_event`, checked after the level and before any request, and describe it. Verify with tool-level tests on the request the fake Outlook gets: 30 (`IsReminderOn` true, `ReminderMinutesBeforeStart` 30), `"off"`, not given (neither field), and refusals that send no request.
- [x] 2.3 Add `reminder` to `update_event`, checked after the level and before the event is read. Its description says the values, that only the named occurrence of a repeating event changes, and that attendees of a meeting the person organises may get an update. Verify with tool-level tests: the reminder alone, `"off"`, not given, a valid subject with a bad reminder (no request), and the description's two warnings.
- [x] 2.4 Check the levels. Verify with tests in `outlook/tests/test_enforcement.py`: `readonly` refuses a reminder; `self-events` sets one on an event without attendees and refuses one on an event with attendees, naming `calendar:full`, with no `PATCH` sent; `full` sets it.
- [x] 2.5 Document it: in `docs/outlook.md`, that agents can see and set an event's reminder, that a meeting's needs **full**, and that the alert shows in Outlook; in `outlook/DESIGN.md`, the parameter in the calendar tool list. Verify with `node scripts/check-doc-links.mjs`.

## 3. Checks

- [x] 3.1 Run `tests/run-sidecar.sh outlook` on the `lollotest` VM, `node scripts/check-doc-links.mjs` and `openspec validate outlook-event-reminders --strict`, and confirm all pass.
- [x] 3.2 With the change deployed as a dev build and the mailbox owner's agreement, use the `outlook` MCP server on a test event without attendees: create it with a reminder, read it back, change the reminder, turn it off, and create one with no `reminder`. Confirm each in Outlook too. If Outlook refuses or ignores the fields, record it in design.md and stop for a decision.
- [ ] 3.3 (Skipped by the person on 2026-12-27, see design.md.) On the same mailbox, with calendar at `full`, set the reminder of one occurrence of a test series and confirm the others keep theirs. Then change only the reminder of a test meeting the owner organises, with one attendee who agreed to it, and note whether that attendee gets an update. Last, on a test meeting that someone else who agreed to it organises and invites the owner to, change only the reminder, then delete the owner's copy, and note whether the organiser or another attendee gets anything; that decides whether the allowed-recipients list can leave such meetings out. Everyone on the test meetings must be on that list, or it must be empty. Record all the results in design.md, and correct `update_event`'s description and its test if they differ from what it says.
