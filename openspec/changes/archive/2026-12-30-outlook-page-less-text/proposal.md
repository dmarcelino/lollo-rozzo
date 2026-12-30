# Proposal

## Why

The Outlook page grew with SharePoint, Teams, Planner and screening. It now shows every setting and every explanation at once, so a person scrolls a long way and stops reading, also where a point matters.

## What Changes

- **Collapsible panels.** Email starts expanded. Screen mail, SharePoint, Teams chats and Planner start collapsed, and so does Sign-in hosts inside the first panel.
- **A short status on a collapsed panel,** such as "Connected, readonly" or "3 withheld", in the warning colour when something needs the person. Email shows its title only.
- **A panel opens by itself** when a link or a save leads into it, or when it has an error to show.
- **Refused sign-in hosts** show as a number to review. They stand out only when one of them stopped the sign-in: many are refused during a sign-in that works.
- **"What agents may do" becomes "Email",** with "What agents may do" as the heading over its three levels: Mail, Calendar and Tasks.
- **Screen mail moves** to right after Email, as a panel of its own.
- **Less text.** The paragraphs on whose limits these are, the IT department and unchecked text go behind an (i) that opens on a click or tap. Planner's "Before you set a level" goes: its points move to the level lines and Planner's (i). Teams' text is cut in the same way once it is connected.
- **What stays in view:** "Before you connect" for Teams, that Teams shows an agent's messages as the person's own, that agents read every plan the account can open, and that a deleted task is gone for good.

No setting, level, default, form field or address changes, and nothing changes for agents.

## Capabilities

### New Capabilities
- `outlook/settings-page`: how the Outlook page presents its settings: which panels start open, what a collapsed one says, when one opens by itself, and which explanations stay in view.

### Modified Capabilities

None. The requirements of `outlook/teams-connection`, and those in the open changes `planner-access` and `teams-self-messages`, on what the page must say still hold: every point stays on the page. The new capability says when a point may sit behind an (i).

## Impact

- `outlook/src/lollo_outlook/`: `templates/page.html`, `static/app.css`, a new small script, `app.py` (the statuses, which panel is open, the level lines, a route for the script) and `signin.py`/`service.py` (which host stopped the last sign-in).
- `outlook/tests/`: the page's tests, some of which find a section by the order of the panels or assert texts that move.
- `docs/outlook.md` and `outlook/README.md`.
- No new dependency, container, network, volume or stored data. The Teams and Planner list pages, and other lollo pages, stay as they are.
