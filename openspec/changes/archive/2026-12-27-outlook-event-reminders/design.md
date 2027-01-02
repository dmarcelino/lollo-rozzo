# Design

## Context

See proposal.md for why.

- **The API:** an event in Outlook REST v2.0 has `IsReminderOn` (Boolean) and `ReminderMinutesBeforeStart` (Int32). Microsoft's v2.0 reference lists both as writable. That API is retired, so only a real mailbox shows that they still work.
- **The client:** `outlook_client.py` turns Graph's names into v2.0's and back (`to_api`, `from_api`), whatever the field. It asks for events with no `$select`, so both fields should already be in every answer.
- **The tools:** `_event_summary` picks what agents see. `create_event` and `update_event` build the request field by field.
- **The level check:** `update_event` reads the event first and asks for `full` when it has attendees, because Outlook may tell them of a change.

## Goals / Non-Goals

**Goals:**
- One value to read and one to write, that a small local model gets right.
- No way for a reminder to reach past what the calendar level allows today.

**Non-Goals:**
- A lower level for a change of the reminder alone (see Decisions).
- Saying whether an event repeats, or changing a series.
- Several reminders on one event: Outlook keeps one.

## Decisions

- **The calendar levels stay as they are.**
  - A reminder change on an event with attendees needs `full`, like any other change. Decided by the person on 2026-12-27.
  - The cost: at `self-events` an agent can't set a reminder on a meeting, which is a common request. The guide says so.
  - Rejected: allowing a change of the reminder alone at `self-events` on meetings the person is invited to. It would let an agent silence a meeting's alert at a level that can't touch meetings today, and it relies on Exchange telling nobody, which Microsoft doesn't document.
- **One `reminder` parameter, minutes or `"off"`.**
  - Minutes send `isReminderOn: true` with `reminderMinutesBeforeStart`. `"off"` sends `isReminderOn: false` alone.
  - Rejected: two parameters that mirror the API. They allow "off, 15 minutes" and "15 minutes" without turning it on.
  - Rejected: `-1` or `null` for off. `null` is how a tool call leaves a parameter out, and `-1` reads as a time after the start.
- **One `reminderMinutes` in answers, `null` when off.**
  - Outlook can keep a number of minutes on an event whose reminder is off. Showing both fields would invite an agent to report that number.
  - The number is passed on as Outlook gives it, even outside the range the tools accept, since the person may have set it in Outlook.
- **The value is checked in the tool, not by the parameter's type.**
  - The answer is then the tool's own `{"error": ...}`, like the date range's in `list_messages`, and not a schema error.
  - Digits in a string (`"30"`) count as minutes, since models send them. `true` and `false` are refused: Python would take them as 1 and 0.
  - An empty string counts as not given, as elsewhere in these tools.
- **The order of checks:** the level the call needs whatever the event, then `reminder`, then the read of the event for its attendees. A bad value never reaches Outlook, and a refused level is still what a person without access hears first.
- **0 to 40,320 minutes.** Four weeks is Google Calendar's limit too, so an agent that uses both meets one rule. A negative value, a reminder after the start, is refused.
- **Nothing is sent when `reminder` is left out.** Outlook then applies the person's own default. Setting one here would override it.

## Risks / Trade-offs

- [v2.0 refuses or ignores the fields] → Task 3.2 tries them on a real mailbox before the change is done. If they fail, record it here and stop for a decision.
- [A reminder change on a meeting the person organises emails its attendees] → It needs `full`, which already allows writing to attendees, and the description warns the agent. Task 3.3 finds out, and the description is corrected if nothing is sent.
- [An agent sets a reminder on one occurrence and says the series has it] → The description says only the occurrence named changes. Task 3.3 confirms it.
- [An all-day event counts from midnight, so "9:00 that morning" can't be set] → Accepted. An agent can set 900 minutes, which is 9:00 the day before.
- [An agent steered by injected text turns reminders off] → Only on events its level already lets it change or delete.

## Migration Plan

None: an optional parameter and one more field in answers. Rolling back is the previous build. Reminders already set stay in Outlook.

## Decisions during implementation

- **A whole number written with a decimal point (`30.0`) counts as minutes.** JSON doesn't tell `30` from `30.0`, and models send both. `30.5` is refused.
- **Text is accepted only as `"off"` or plain digits.** `"OFF"`, `" 30 "` and `"30 minutes"` are refused, with the answer that says what is expected: the spec allows no other value.
- **`update_event`'s description names the level for a reminder on a meeting.** The old text said "changing only your own event's details needs calendar:self-events", which an agent could read as covering a meeting's reminder.
- **The tool tests are in a file of their own,** `outlook/tests/test_event_reminders.py`. The level tests are in `test_enforcement.py` and the test of an event without its text in `test_gate.py`, as the tasks say.
- **The allowed-recipients list applies to a reminder on any meeting, as it does to every change of one.** `update_event` refuses to change an event while someone on it is not on the list. That rule was on the target branch when this change was rebased onto it, and it is kept as it is. It also covers a meeting someone else organizes, whose reminder an agent then can't set. The person preferred to leave those meetings out of the list (2026-12-27); that loosens the rule for every change, not only reminders, so it is not done here. Microsoft doesn't say whether a change to a guest's copy, or deleting it, tells the organizer: task 3.3 tries it.

## Results on a real mailbox

- **Task 3.2 works** (the person's report, 2026-12-27, on dev build `v0.6.0-dev.outlook-mcp-experimental-rest.6`): Outlook REST v2.0 still takes and returns the two reminder fields.
- **Task 3.3 was skipped by the person** (2026-12-27). So these stay unconfirmed:
  - that a reminder set on one occurrence leaves the rest of the series as it was. `update_event`'s description says so, from how the API names occurrences;
  - whether attendees get an update when only the reminder of a meeting changes. The description says they may;
  - whether changing or deleting a guest's copy of a meeting tells its organizer. Until that is known, the allowed-recipients list keeps applying to those meetings too.
