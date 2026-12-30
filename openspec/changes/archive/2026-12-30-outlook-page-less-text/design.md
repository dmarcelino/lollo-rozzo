# Design

## Context

See proposal.md for the reason and [the spec](specs/outlook/settings-page/spec.md) for the behaviour. What shapes the approach:

- The page is one Jinja template (`page.html`), rendered by `show()` in `app.py`. Its CSP allows only its own scripts and styles, and no inline ones. `lollo.css` is shared by all lollo pages; `app.css` is Outlook's own.
- Saves redirect to a fragment (`/outlook/#planner`), and `gate.py`'s answers give people `/outlook/#withheld`. A fragment never reaches the server. A refused form is answered by `show()` directly, without a redirect.
- `signinhosts.py` notes every host the proxy refused since the sign-in started, also when the sign-in worked. The page can't tell which one stopped it: that is only in the words of `refused_host()`.
- Three open changes touch the same page: `planner-access`, `teams-self-messages` and `sharepoint-read-only`. Their code is on this branch; their specs are not in `openspec/specs/` yet.

## Goals / Non-Goals

**Goals:**
- Work without a script, except for opening a panel from a link.
- Keep every point that a spec asks the page to make, and one place that decides each status.

**Non-Goals:**
- Remembering which panels a person left open. Each visit starts the same.
- Changing `lollo.css` or another lollo page, the lists of chats and plans, or the hints next to form fields.
- Adding hosts to Microsoft's fixed list. That is task 8.2 of `outlook-rest-streamed-signin`.

## Decisions

### D1. Panels are `<details>`, with the id on the `<details>`
`<details class="card panel" id="planner">`, with `<summary>` holding the `<h2>` and the status. It works with keyboard, touch and screen readers, and without a script. The sign-in hosts are a `<details id="hosts">` inside the first card, which stays a `<section>`. The ids stay as they are, so links and redirects do too.

The status is hidden while the panel is open, since the panel says the same in full. The marked one has the class `warn`, and its words say what is needed, so colour is never the only sign.

*Alternative:* tabs or a page for each service. They hide more, need a script or more routes, and break existing links.

### D2. A small script opens the panel a link leads to
`static/panels.js`: on load and on `hashchange`, find the fragment's element, open it if it is a `<details>`, open every `<details>` around it, and scroll to it. It reads the fragment only as an id. It is a file of its own because `app.js` stops at once when no sign-in is shown.

Browsers are starting to open a `<details>` for a fragment inside it, but not for one on the `<details>` itself, and not all of them do.

*Alternative:* `?open=planner` in the redirects, which needs no script. Links agents already gave don't have it, and it would stay in the address on every reload.

### D3. The server opens a panel that has an error
`show()` already gets one error per panel (`sharepoint_error`, `teams_error`, `planner_error`, `refused` for screening). The template sets `open` on the panel whose error is set. A refused host form comes as `signin_error`, so `allow_host` also asks for the hosts panel to be open.

### D4. One pure module makes the statuses
`panels.py`: from `service.status()` and screening's state to a text, whether it is marked, and whether the panel is open, for each panel. No I/O, so each row below is a plain test. First match wins:

| Panel | Status |
|---|---|
| Sign-in hosts | a host stopped the sign-in: "N to review", marked, open · refused: "N to review" · else "N allowed" |
| Screen mail | off: "Off" · on with a problem: "On, not working", marked · "N withheld", marked · items reached agents unscreened in the last day: "On, N unscreened" · "On" |
| SharePoint | off: "Off" · a host connecting: "Connecting" · a needed host not connected: "Sign-in needed", marked · "N sites asked for", marked · no site listed: "No sites listed", marked · "Connected" |
| Teams chats | off: "Off" · "Connecting" · "Not connected", marked · connected but closed to agents: "Agents can't read", marked · "Connected, `<level>`" (`readonly` when the token only reads) |
| Planner | off: "Off" · "Connecting" · "Not connected", marked · "Connected, level off" · a level that writes and no plan listed: "Connected, `<level>`, no plans listed" · "Connected, `<level>`" |

"1 site asked for" in the singular. SharePoint's needed hosts come from the listed sites, through the function in `sharepoint_paths.py` that already maps a site to its host; with none connected, a sign-in is needed whatever is listed. Without this, someone who lists only sites and never uses OneDrive would see a warning for ever, and would learn to ignore it.

### D5. The sign-in remembers which host stopped it
`signin.py` raises `refused_host(off_site)` in two places. A `SigninError` for it carries the host, and the sign-in keeps it as `stopped_by`, cleared when a sign-in starts. `status()` gives it only while the host is still in `hosts.refused()`, so allowing the host ends the mark. It is kept in memory only, like the refused hosts.

*Alternative:* looking for the host in the message's text. It breaks when the words change.

### D6. The (i) is a button with the `popover` attribute
`<button type="button" class="info" popovertarget="teams-limits" aria-label="About these limits">i</button>` and a `<div popover id="teams-limits">`. It needs no script, closes with Esc or a tap outside, and gives the focus back. The button can sit at the end of a sentence, which a `<details>` can't. It has a tap area of at least 24 px. A browser without `popover` ignores the attribute and shows the text in place, which is the fallback the spec asks for; `app.css` therefore styles the popover without hiding it.

The button is never inside a `<label>`, where a click would also choose the level. The radio of `self-messages` keeps `aria-describedby` on its popover's text, which is read also while hidden.

*Alternative:* `title` or a hover tooltip. Neither works on a phone.

### D7. The texts

**SharePoint** keeps its first paragraph, followed by (i): *Read-only is this service's own limit, not Microsoft's: what it keeps could do whatever you can do in SharePoint. It uses your own sign-in and not an app your company approved, so for a company account ask your IT department first. Nothing checks the text inside a file before an agent reads it.*

**Teams, off:** "Agents can list, read and search your Teams chats once you connect them." (i), then "Before you connect" as it is now.

**Teams, on:** the state, then "Agents can read your chats with colleagues. You keep N chats private and allow N with people from outside." The (i) follows that sentence, or the state when Teams isn't connected.
- (i): *Agents can never react or delete, nor write to anyone but you, and only if you allow that. Channels are always left out. These limits are this service's own, not Microsoft's: what it keeps could do more, such as write to other people. Nothing checks the text of chats before an agent reads it. It uses your own sign-in and not an app your company approved, so for a company account ask your IT department first.*
- `readonly`: "list, read and search those chats"
- `self-messages`: "also write to you, in your own chat with yourself. Teams shows these messages **as your own**." (i): *Agents can write in that chat and to nobody else, and can't read it. Your organization keeps or reviews these messages as yours, where it does that. Each starts with a line such as "from Lucius:" with the name the agent gives itself; nothing checks that name. The chat shows as unread, but don't count on a notification from Teams.*

**Planner, off:** "Agents can work with your Microsoft Planner plans, as far as the level you set." (i), then the button and its hint.

**Planner, on:** the state, then "What agents may do" (i) and the levels. The same (i) in both: *Every limit here is this service's own, not Microsoft's: what it keeps could do far more than Planner. It uses your own sign-in and not an app your company approved, so a company account needs your IT department's agreement. Nothing checks the text of plans for instructions meant for agents, also when screening is on: anyone who can write in one of those plans can put text in front of an agent. A task is your own when you are its only assignee, also when a colleague created it; a task assigned to nobody is not. Only `full` lets agents delete. A deleted task can't be recovered, and text an agent overwrites can't be brought back either. Premium plans can't be used.*
- `readonly`: "read **every plan your account can open**, not only the ones you list"
- `create`: "also add tasks, for nobody or for you. Everyone in the plan sees them **under your name**"
- `edit`: "also change tasks assigned only to you: agents can overwrite their title, description and checklist, for good"
- `manage`: "also change anyone's tasks, so agents can overwrite your colleagues' too, assign them to the people listed below, and take people off them"
- `full`: "also delete any task, for good", with "Can't be undone" as now

What agents write at `edit`, `manage` and `full` also shows under the person's name; each level includes the ones above it, as the hint below the levels says.

The level lines hold bold words, so the template writes them, or `app.py` holds them as `Markup` constants. Never build one from a value.

### D8. The open changes' specs stay as they are
Their requirements say what the page must say, "next to" or "beside" a choice. The points stay there, some behind an (i) beside that choice, which the new spec allows. So this change can be archived before or after them.

## Risks / Trade-offs

- [A person changes a level without opening the (i)] → the points that decide the choice stay in view (spec), and Teams' "Before you connect" is untouched.
- [A marked status that stays for weeks is ignored] → only what the person can act on is marked. Refused hosts and an unused OneDrive are not.
- [A status and its panel disagree] → both come from the same `status_info`, and tests cover each row of D4.
- [Tests that cut the page by the order of ids give empty text and pass on "not in"] → the helpers `section()` in the Teams and Planner tests end at `id="screening"`, which now comes earlier. They change first, to cut at the end of the panel itself.
- [Scrolling to a panel just opened lands in the wrong place] → the script opens first, then scrolls. Checked in a browser.

## Migration Plan

Nothing is stored and no address changes, so an upgrade or a rollback needs no step.

## Decisions during implementation

- **`stopped_by` is taken when a step is over, for Outlook and for SharePoint.** SharePoint opens two hosts, and Cancel replaces why each failed, so the sign-in reads the refused hosts from how the hosts ended and not where the error is raised. A cancelled sign-in marks nothing.
- **A marked status is also bold.** "2 to review" has the same words marked and not marked, and a person can collapse the hosts after a refused host opened them, so colour alone would tell them apart.
- **The (i) opens in the middle of the screen, over a light scrim.** That is where a browser puts a popover by itself. It fits at 360 px and needs no script or anchor positioning, which not every browser has.
- **The (i) of `self-messages` stands beside its label,** at the end of the line, since D6 keeps it out of the `<label>`.
- **The template writes the level lines,** the first of D7's two ways, in one macro for each service. The second, `Markup` in `app.py`, is refused by `test_pages_opt_out_of_email_obfuscation`: no lollo page marks text as safe.
- **The explanations are split into paragraphs** in the popover. Their words are D7's.
- **Collapsed panels have a width of 100%.** `lollo.css` lays cards out in a flex column, and with `margin: auto` a collapsed one shrank to its title. Seen in the browser; no test in pytest can show it.
- **The guide got a table of the marked statuses** and what to do about each, since they are new to people who know the page.
- **D4 got three statuses after the review,** since its table broke the spec's "A status SHALL NOT claim more than agents can do now". "No sites listed" is marked, as agents can't use SharePoint until the person lists one. "Connected, edit, no plans listed" is not, as reading works. "On, N unscreened" is not: the count is of the last day, so a mark would stay up to a day after screening works again. The page can't tell that the model is down now, only that none is set or that the mail screen doesn't answer. So while a model is down, the header gives the count without the mark the spec asks for: a known limit, accepted by the user on 2026-12-30. A correct mark needs `lollo-mail-screen` to report whether its model works, which is a change of its own.
