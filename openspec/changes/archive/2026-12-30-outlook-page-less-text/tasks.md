# Tasks

## 1. Statuses

- [x] 1.1 Keep the host that stopped the last sign-in (`signin.py`, both places that raise `refused_host`) and give it in `service.status()` only while it is still refused (D5). Verify with pytest: a sign-in stopped by a refused host gives it; a sign-in that works with refused hosts, a new sign-in and allowing the host don't.
- [x] 1.2 Add `panels.py`, pure, with the statuses of D4 and which panel is open (D3, D4). Verify with a pytest table that covers every row, the order when several hold, "1" in the singular, the unused and the listed OneDrive, and that no status holds a host, site, subject or sender.
- [x] 1.3 Add `panels.py` to the file table of `outlook/README.md`. Verify `node scripts/check-doc-links.mjs`.

## 2. Panels

- [x] 2.1 Make `section()` in `test_teams_settings.py` and `test_planner_settings.py` cut at the end of its own panel instead of at `id="screening"`, and fail when it finds nothing. Look for other tests that rely on the order of the page, `test_sharepoint_settings.py` included. Verify that the suite passes on the page as it is now.
- [x] 2.2 Turn the panels of `page.html` into `<details>` with their ids, statuses and `open` (D1, D3), move Screen mail to right after Email, make the sign-in hosts a `<details>` in the first card, and have `allow_host` open it on an error. Verify with pytest: the order, which panels are open on a plain visit and after each kind of error, and the statuses in the headers.
- [x] 2.3 Rename the Email panel, with "What agents may do" as the group's heading over Mail, Calendar and Tasks (a `fieldset` and `legend`). Verify with pytest that the three labels are there and that saving the form still works.
- [x] 2.4 Style the panels in `app.css`: a header with a marker, title and status, at least 44 px high, a visible focus, long statuses that wrap, and the status hidden while open. Verify in a browser at 360 px and desktop width.
- [x] 2.5 Add `static/panels.js` (D2), its route and its `<script>`. Verify with `node --test` (`outlook/tests/panels.test.mjs`): a panel's own id, an id inside one (`withheld`, `asked-sites`), `hosts`, an unknown id, a malformed fragment and `hashchange`; and with pytest that the page loads it.
- [x] 2.6 Update `docs/outlook.md` (the refused host in step 3, "Email" in step 4, the panels' order, that SharePoint, Teams, Planner and screening are collapsed and what their status says) and the `app.py`, `templates/`, `static/` and `tests/` rows of `outlook/README.md`. Check that the `outlook-flow` diagram names nothing that changed. Verify `node scripts/check-doc-links.mjs`.

## 3. Less text

- [x] 3.1 Add the (i) button and its popover to the template and `app.css` (D6), and use it for SharePoint. Verify with pytest that the button names what it explains, that its target exists, that no button is inside a `<label>`, and that the three SharePoint points are in it.
- [x] 3.2 Cut Teams' text to D7 in each state: off, connecting, connected, not connected, connected but closed to agents, and a token that only reads. Verify with pytest that "Before you connect" and "as your own" are in view, that every point of the `teams-connection`, `teams-reading` and `teams-self-messages` specs is still on the page, and that `self-messages` keeps its description for screen readers.
- [x] 3.3 Cut Planner's text to D7 and remove "Before you set a level". Verify with pytest that every point of `planner-access`'s two "The page says" requirements is on the page next to the levels, and that the lines for `readonly`, `create`, `edit`, `manage` and `full` say what the spec keeps in view.
- [x] 3.4 Bring `docs/outlook.md`'s table of Planner's levels in line with the new lines where they differ. Add to the Rules of `outlook/README.md` that a point which decides a choice stays in view and others may go behind an (i), with a link to the spec's reason. Verify `node scripts/check-doc-links.mjs`.

## 4. Checks

- [x] 4.1 Run every command of `outlook/README.md`'s "Build and test". Verify that all pass, and name any that can't run on this machine.
- [x] 4.2 In a browser, with made-up data, at 360 px and desktop width: open each panel and (i) by mouse, touch and keyboard alone; follow `/outlook/#withheld`, `/outlook/#planner` and `/outlook/#hosts`; save each form and make each one fail; load the page with scripts off. Verify each scenario of the spec, and compare the height of the page before and after.
- [x] 4.3 Run `openspec validate outlook-page-less-text --strict`. Verify that it passes.
