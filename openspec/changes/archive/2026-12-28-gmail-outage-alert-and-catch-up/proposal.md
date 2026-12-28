# Proposal

## Why

When Gmail stops being readable (the sign-in expired, Google was disconnected or switched off, Gmail is no longer allowed), Gmail triggers and mail screening stop without telling anyone. Only the Triggers page says so, and people open it after an agent failed to answer, by which time mail may be lost: once an expired sign-in has lasted more than 48 hours, everything that arrived meanwhile is skipped, including mail from the last hour. The 48-hour bound exists so an agent never acts on very old mail; it should not cost the recent mail too.

## What Changes

- **An alert when Gmail stops being checked.** Once Gmail triggers have been unable to read Gmail for 15 minutes for a reason someone must fix, the person gets one notification saying why, since when, and what to do. It covers an expired sign-in, Google disconnected or switched off, and Gmail not allowed, and is sent only when a trigger or mail screening is on. One alert per outage.
- **15 minutes, not 30.** After 30 minutes of being disconnected or switched off, mail that arrived meanwhile is no longer checked. An alert at 30 minutes would arrive just as that happens; at 15 there is still time to reconnect.
- **A long sign-in outage still gets its last 48 hours.** When an expired sign-in is fixed after more than 48 hours, mail that arrived in the last 48 hours is checked, under the same rules and limits as any other mail. Only the older part is skipped, and the page's notice names only that part.
- **Caught-up mail is screened first.** With mail screening on, inbox mail from the outage goes through the screen like new mail, before any trigger acts on it.
- **The same when Gmail's change history has expired.** An expired sign-in fixed within 48 hours, but whose stored history position Gmail no longer accepts, is caught up too, instead of being skipped whole.

Not in this change:

- Google switched off, disconnected or not allowed for more than 30 minutes is still not caught up: that counts as the person's choice.
- A page to review missed mail and choose what to send to an agent. It would build on the search added here.
- An alert for passing errors (Google unreachable, a rate limit). The next successful poll catches those up.
- A second notification when Gmail works again.

## Capabilities

### New Capabilities

- `gmail-triggers/google-outages`: what Gmail triggers do when Gmail cannot be read for a while: when the person is told, and which mail is checked once it is back.

### Modified Capabilities

- `gmail-triggers/mail-screening`: what Gmail is asked for with screening off now includes message ids found by a search, and arrival times. Still metadata only.

`notifications/delivery` does not change: it already lets Gmail triggers send a notice under its own link and tag.

## Impact

- **Code:** `gmail-triggers/src/gmail_triggers/`: `poller.py` (the alert, the catch-up), `google.py` (a search by label and date, and a message's arrival time), `store.py` (one more poll-state key, one more kind of gap), `triggers.py` (the notice's text), `app.py` (the gap's text), `config.py` (two constants). No schema migration.
- **Gmail:** one new read-only call, `users.messages.list` with a date, which every scope the poller accepts already allows. No new consent.
- **Tests:** `gmail-triggers/tests/`: the fake Gmail learns to search; two existing tests change, because they assert that a long sign-in outage is skipped whole.
- **Docs:** `docs/gmail-triggers.md` (step 6), `docs/notifications.md`, `gmail-triggers/README.md` (Rules), `gmail-triggers/DESIGN.md`, `notifications/README.md` (what each sender sends).
- **People:** after upgrading they may get the new alert on devices already enrolled. Reconnecting after a long outage can now start agent runs for mail up to 48 hours old, within each trigger's hourly limit.
- **Mail screening:** this change builds on it, so it lands with or after the `prompt-guard` branch. A catch-up can use up to two days' worth of inbox mail from the day's screening limit at once.
- **Upstream Lettuce:** untouched.
