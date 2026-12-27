# Proposal

## Why

An agent can't see or set the reminder of an Outlook calendar event. Asked to "remind me 30 minutes before", it says its tools don't allow it, and it is right: no calendar tool takes a reminder or shows one. Outlook's API has both.

## What Changes

- `list_events` and `read_event` show each event's reminder as `reminderMinutes`: the minutes before the start, or `null` when it is off. An event withheld or pending under screening doesn't show it.
- `create_event` takes an optional `reminder`: whole minutes before the start, or `"off"`. Left out, Outlook decides, as today.
- `update_event` takes the same `reminder`. Left out, the event's reminder stays as it is. A change of the reminder alone is a valid update.
- Minutes go from 0 to 40,320 (4 weeks). Any other value is refused with an answer that says what is expected, and Outlook is not called.

Not changing:
- **The calendar levels.** `self-events` covers events without attendees. Any change to an event with attendees, its reminder included, still needs `full`.
- **Repeating events.** Agents still can't change a whole series.
- **Outlook tasks' reminders, and Lollo's notifications.** A reminder shows where Outlook shows it.

## Capabilities

### New Capabilities
- `outlook/event-reminders`: how agents see, set and turn off the reminder of a calendar event, the values accepted, and the level it needs.

### Modified Capabilities
None. Outlook's tools are not yet in a main spec, and the calendar levels stay as they are.

## Impact

- `outlook/src/lollo_outlook/mcp_tools.py`: the event summary, `create_event`, `update_event`, their checks and descriptions.
- `outlook/src/lollo_outlook/outlook_client.py`: no change expected. It already turns field names into v2.0's, and events are fetched with all their fields.
- Tests: tool-level tests for reading, setting, turning off, refusals and levels.
- Docs: `docs/outlook.md` (what agents can do with reminders, and that a meeting's needs `full`) and `outlook/DESIGN.md`'s tool list.
- No change to the policy, the page, the stored data, lolloctl, Compose or other services.
