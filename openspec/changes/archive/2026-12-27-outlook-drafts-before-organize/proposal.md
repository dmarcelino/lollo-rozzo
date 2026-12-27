# Proposal

## Why

Outlook's mail levels run `readonly` → `organize` → `drafts` → `send` → `full`, so a person who only wants an agent to write drafts must also let it move mail. Moving is the riskier of the two: an agent can put a message in a folder the person never looks at, or in Deleted Items, and the person may never see it, while a draft is in plain sight in Drafts and sends nothing on its own.

## What Changes

- Mail's levels become `readonly` → `drafts` → `organize` → `send` → `full`. The levels stay cumulative, so:
  - `drafts` allows writing drafts (a new draft, a reply draft, a forward draft), and no longer allows moving, marking read, flagging or categories.
  - `organize` allows everything `drafts` does, plus moving, marking read, flagging and categories.
  - `send` and `full` allow what they allow today.
- The Outlook page lists the levels in the new order, and the guide says what each level adds.
- No migration: no agent uses Outlook yet, so no saved policy needs to keep its meaning.
- Calendar and tasks levels do not change.

## Capabilities

### New Capabilities
- `outlook/permission-levels`: the levels a person sets per Outlook service, what each lets agents do, and that they are cumulative and checked when a tool runs.

### Modified Capabilities
None. Outlook's levels are not yet in a main spec.

## Impact

- `outlook/src/lollo_outlook/levels.py`: the mail order, and the module's note that it follows Lettuce's Google levels, which Outlook's mail order now departs from.
- `outlook/src/lollo_outlook/templates/page.html` shows the order it is given, so it needs no change; the page test checks the order.
- Tests: `outlook/tests/test_levels.py` (order, cumulative permits) and `outlook/tests/test_enforcement.py` or `test_gate.py` (a draft tool runs at `drafts`, a move is refused at `drafts`, both run at `organize`).
- Docs:
  - `docs/outlook.md`: the levels table.
  - `outlook/DESIGN.md`: the permission model table.
  - `outlook/README.md`, if it names the order.
  - `docs/diagrams/outlook-flow.json`: the levels note. Its HTML and SVG are rebuilt with the open diagram rebuild of `outlook-rest-streamed-signin`.
- No change to the stored policy format, lolloctl, Compose or other services. Gmail's levels in Lettuce stay as upstream defines them.
