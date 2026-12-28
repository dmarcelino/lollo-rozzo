# Design

## Context

See `proposal.md` for why. What shapes the approach:

- `Poller.run_once` runs every 2 minutes. When `Google.connect()` or a Gmail call raises `GoogleUnavailable` with a status in `PAUSED` (`DISABLED`, `NOT_CONNECTED`, `GMAIL_NOT_GRANTED`, `RECONNECT`), `_note_pause` stores `paused_since`, and tracks in `chosen_since` and `pause_chosen` whether one of the `CHOSEN` states (all but `RECONNECT`) lasted over `RESUME_AFTER_SECONDS` (30 minutes). `Status.ERROR` (network, rate limits, other refusals) is never a pause.
- When Google is back, `_poll` compares the time since `last_ok` with 30 minutes (chosen) or `CATCH_UP_SECONDS` (48 hours, otherwise). Under the limit it reads on from the stored `history_id`; over it, `restart_at` moves to now and records one gap for everything.
- **Disconnect in Lettuce looks the same as switching Google off.** `renderSidecarConfig` (upstream `bff/src/google/settings.ts`, v0.52.0) writes `enabled: false` whenever nothing is served, a dropped grant included, so both reach us as `DISABLED`. An expired sign-in keeps its grant (`lostAt`) and stays enabled, so it reaches us as `RECONNECT`, from Google's `invalid_grant`.
- Gmail keeps change history for a limited time and gives no guarantee; after a long outage the stored position is likely refused (404, `HistoryExpired`).
- With mail screening on, `_poll` first runs `_screen`: messages whose `added` labels hold `INBOX` join a queue, up to `MAX_SCREEN_PER_POLL` (50) are read in full and judged, and that stage commits its own transaction. Matching then lets a message run, wait, be held or be quarantined by its verdict; one that is neither queued nor judged runs. So a message the stage never saw as inbox mail runs unscreened.
- Notices already go through `lollo_common.notify.Notifier`, whose `send` returns whether the service accepted the notice and never raises.

## Goals / Non-Goals

**Goals:**
- The person hears of an outage while reconnecting still saves all the mail.
- One way to read "what arrived since time T", which a later review page can reuse.

**Non-Goals:**
- Telling a deliberate Disconnect from an accidental one. Lettuce does not record it.
- Recovering the labels a caught-up email had when it arrived.

## Decisions

### 1. Alert at 15 minutes, for all four paused states

`PAUSE_NOTICE_AFTER_SECONDS = 15 * 60`, counted from `paused_since`. For the chosen states the catch-up is lost once the state has lasted 30 minutes, so an alert at that point could only report the loss. With a 2-minute poll the alert goes out 15 to 17 minutes after the first failed check, which leaves over 10 minutes to reconnect.

- *Alternative: only `RECONNECT`.* It would miss Disconnect, which the poller cannot tell from a switch-off. Someone who switches Google off on purpose with triggers on gets one notice. Accepted.
- *Alternative: alert at the first failed check.* It would fire for a token file caught mid-write and for Disconnect then Connect, the short spells the poller already tolerates.
- *Alternative: include `ERROR`.* A rate limit or a Google outage passes by itself, loses no mail, and leaves the person nothing to do. A permanent `ERROR` (for example a deleted OAuth client) stays visible only on the page, as today.

### 2. The alert's state is one more pause key

`pause_notified` joins `PAUSE_CLEARED`, so whatever ends a pause clears it. After `_note_pause`, `run_once` sends the notice when `paused_since` is at least 15 minutes old, `pause_notified` is unset, `history_id` is set (Gmail worked once) and an enabled rule exists or `screen_on()`: an outage stops screening too. It sets `pause_notified` only when `send` returned true, so a refused notice is retried every poll, far below the service's rate limits. A crash between the two sends the notice twice; the fixed tag, `gmail-triggers-google`, makes the second replace the first on the device.

The payload comes from a pure function in `triggers.py`, beside `new_sender_notice`: title "Gmail isn't being checked", link `/gmail-triggers/`, and a body per status with `last_ok` in the stack's time zone. The link cannot open Lettuce's settings, because a sender may link only under its own prefix; the page it opens already says where to go. The log line holds the status and the outcome.

### 3. Catch up by searching Gmail by date, not by history

New `Gmail.arrived_since(label_ids, since)`: for each label, `messages.list` with `labelIds=<label>`, `q=after:<epoch seconds>` and `fields=messages/id,nextPageToken`, at most `MAX_HISTORY_PAGES` pages. It returns message ids with the labels they were found under, the same shape as `HistoryPage.added`, so the rest of `_poll` (`_screen`, filtering, fetching, `match`, `_by_verdict`, `screen_new_senders`, `plan`, `record_poll`) runs unchanged on either source.

- *Alternative: read history from the old position and drop what is too old.* It keeps the labels as mail arrived, but fails exactly when the outage is long, so the search would be needed anyway, and 20 days of history is read to use two.
- *Alternative: one search with all labels in `q`.* `q` takes label names, which need quoting and can change; `labelIds` takes ids, but several mean "all of them", not "any".

Labels are therefore the current ones. An email archived during the outage no longer matches an inbox trigger, which is reasonable: the person dealt with it. An email labelled by hand during the outage does match, unlike in normal polling. The guide says both.

**With screening on, `INBOX` is searched too, and last.** `_screen` picks its mail by `INBOX` in `added`, so without this search an inbox email found only under a trigger's own label would run unscreened. Last, because an email that arrives between two searches could otherwise be found under a trigger's label and missed in the inbox. The result still lists inbox messages first, oldest first, the order `_screen` expects.

- *Alternative: read each message's labels before screening.* One more Gmail call per message, for what one search per catch-up gives.

### 4. When it is used

| Outage | Within its limit | Over its limit |
|---|---|---|
| Chosen (over 30 minutes in a chosen state) | n/a | start from now, `GAP_PAUSED`, as today |
| Sign-in expired, 48 hours or less | history, as today; the search from `last_ok` if the history expired | n/a |
| Sign-in expired, over 48 hours | n/a | the search from now minus 48 hours, `GAP_OLDER` for the rest |
| No pause, history expired (the stack was down) | start from now, `GAP_EXPIRED`, as today | same |

The search starts 10 minutes before `last_ok` (`CATCH_UP_OVERLAP_SECONDS`), never earlier than 48 hours ago, so mail that arrived while the last good poll ran is not lost; `handled` drops the repeats.

The age bound is checked again on each message before matching: `Gmail.message` and `Gmail.message_full` also ask for `internalDate` (carried by `FullMessage.metadata()`), and one older than the window, or without a usable date, is marked handled and starts nothing. The rule that an agent never acts on very old mail then does not rest on how Gmail reads `after:`.

### 5. Take the new position first, move it last

`profile()` is read before the search and becomes the new `history_id`. Mail that arrives during the search is found by it, by the next poll's history, or by both, and `handled` removes the duplicate. Runs, handled ids, the new position and the end of the pause are written by one `record_poll` call, which gets an optional gap to insert in the same transaction. If Gmail fails partway, none of that is written, the pause stays, and the next poll starts the catch-up again. What `_screen` already committed (the queue, verdicts, Gmail labels) stays, as after any failed poll, and is not done twice, because `_screen` skips messages that are queued or judged.

### 6. More than 200 emails

`MAX_FETCH_PER_POLL` still applies to what matching fetches: mail a trigger's labels cover and that screening did not already read in full. Inbox mail no trigger watches never takes a place; it only joins the screening queue, which has its own limits. `messages.list` returns the newest first, so the catch-up takes the newest 200, from each of the triggers' labels in turn, then handles them oldest first by `internalDate`. The rest become today's "too many arrived at once" gap. After an outage the recent mail is worth more than the oldest, which normal polling keeps.

### 7. The older part is a gap of its own kind

`GAP_OLDER` (`"older"`) stores `start = last_ok` and `end = now`, as the other kinds do, and `gap_text` shows the end as `end - CATCH_UP_SECONDS`. Storing the shown end instead would hide the notice after 5 days, not 7, because `gaps_since` filters on `end`. The Dismiss button's label uses the same shown times. The `gaps` table does not change.

## Risks / Trade-offs

- [After reconnecting, an agent acts on mail up to 48 hours old that the person already answered] → The same bound as today's catch-up of shorter outages; the hourly limit and the 30 emails per run apply, and the guide says so.
- [A large catch-up fills the screening queue: past 1,000 screen calls a day, or an hour of waiting (about 1,500 emails at 50 a poll), mail counts as unscreened and its runs go ahead] → The existing limits and rule (`mail-screening`: "Screening never stops mail"), counted on the page as today. Two days of one person's inbox is normally far below both.
- [Mail already in the screening queue when an outage starts, or when a catch-up fails partway, has waited over an hour once Gmail is back, so it runs unscreened] → Existing behaviour of `SCREEN_WAIT_SECONDS`, which counts outage time. Not changed here; worth its own change.
- [The person has no device enrolled for notifications] → The service accepts the notice and nobody sees it. The page still shows its banner, as today.
- [The access token can outlive a revoked sign-in by up to an hour] → Mail is still checked during that time, so the 15 minutes rightly start when checking stops.

## Migration Plan

None. New poll-state keys and the new gap kind appear when first used. A stack upgraded during an outage already has `paused_since`, so it gets the alert at the first poll and the 48-hour catch-up on reconnecting. An older release reads a `GAP_OLDER` row with its fallback text ("Gmail's change history had expired"), which is wrong in the reason only, and ignores `pause_notified`.

## Decisions during implementation

- **Mail that arrives during the searches is left to the next poll** (changes decision 5). Decision 5 relied on `handled` to drop what both the search and the next poll's history find. But with screening on, mail that arrives after its trigger's label was searched and before `INBOX` was is found as inbox mail only; marked handled, its trigger would never see it. So after the searches the poller reads the history from the new position once, and leaves out what it lists: the next poll gets that mail with every label it arrived with.
- **Mail a failed try moved to Spam still gets its rules** (adds to decision 5). No search finds mail in Spam, so after a catch-up that failed once screening had committed, the retry would never note which rules the quarantined mail matched, and a release would start nothing, against `mail-screening`, "A Gmail failure loses no verdict or quarantine". Quarantine entries not yet marked handled (`quarantine_unhandled`) therefore join the catch-up.
- **The search never reaches back past the last start from now** (narrows decision 4). The 10-minute overlap could reach into a time the person had Google switched off, or before the first poll, when an outage starts within 10 minutes of either. A new state key, `checked_from`, bounds it. A store without the key behaves as decision 4 says.
- **A trigger's label that no longer exists is not searched.** Gmail may refuse a search for an unknown label, and the catch-up would then fail at every poll. It asks for the label list first, a call the sidecar already makes for the form.
- **`arrived_since` returns an object, not a list**: `added` in the shape decision 3 gives, and the ids per label, newest first, which decision 6 needs to take the newest from each label in turn.
- **A short disconnection whose history expired is caught up too**, like an expired sign-in: decision 4's table names only sign-ins, but a chosen state of under 30 minutes is not a choice (`CHOSEN`), so it is treated as any other pause.
- **One place formats times for people**: `_fmt_time` moved from `app.py` to `triggers.py` as `local_time`, since the notice needs it too.
- **The docs' notice list had no row for Gmail triggers**, so the new row in `docs/notifications.md` lists its existing notices as well. No diagram changed: no container, route or connection did.
- **The notice's wording also follows whether the pause counts as chosen** (adds to decision 2, after review). A notice refused until then, or an expired sign-in after a long switch-off, would otherwise promise mail that is skipped. The expired sign-in's notice also warns that a Disconnect of over 30 minutes loses the mail.
- **A catch-up's "too many at once" gap spans the searched period, and the `GAP_OLDER` notice says how many newer messages were left out** (adds to decisions 6 and 7, after review). Stored as "now", it pointed people at the reconnection for mail up to two days older.
- **The age check skips mail a failed try moved to Spam** (narrows decision 4, after review). By a late retry it could be past the window, and its rules would never be noted. It starts no run by itself; the person's release does.
- **Mail is queued for the screen before anything moves, and moved mail is looked up after the screening stage** (added when this branch met `sharepoint`, where a Spam move whose answer was lost is settled by a later poll). In a catch-up that later poll searches, and no search finds mail in Spam: the mail was listed without its rules, or, when the service stopped in between, not listed at all.
