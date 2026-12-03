# Design

## Context

See `proposal.md` for the motivation and `SECURITY_AUDIT.md` (SEC-105, SEC-107, SEC-108, SEC-117, SEC-119) for the evidence. What shapes the approach:

- **Browser.** All tabs of a task share one browser context, so one cookie jar. `start_task` loads every kept sign-in through `sessions.initial_state()`, which returns the sites it loaded; today that set goes only to the audit log. `_tab(task, tab_id, acting=True)` is the one place every acting tool passes; it refuses only a tab the person controls. A checkout hand-off holds a `HeldCheckout` (tab, element handle, key, URL). `close_tab` goes through `_tab` with `acting=True`. Hand-offs end by answer, expiry or task end (`handoffs.py`).
- **News Radar.** A source reads one URL (`spec["url"]`; its pages are that URL with a page parameter). Confirmed sites are one stack-wide table. `monitor_put` decides `entering = current is None or (not current.awaiting and bool(unconfirmed))`. `source_put` holds a change only when it moves to an unconfirmed site, through `hold_spec` and the page's move routes. `monitor_fingerprint` hashes `confirm_view`, the (source, site) pairs.
- **Vault.** `identity_provider_login(kind, fields)` matches only the login's websites against `("google.com",)`. `request` shares without asking when every field is marked so, otherwise creates a pending request; both paths start from the same secret lookup. The vault's config already holds `allowed_users` (lower-cased, for Access).
- **Text.** `lollo_common.text.one_line` turns C0, C1, U+2028 and U+2029 into spaces. Gmail triggers, News Radar, notifications and the executor use it. The browser has its own `_one_line`, which only collapses whitespace. Gmail triggers' `app.py` has a multi-line `_CONTROL` for bodies shown on its page.
- **News Radar's cleaner.** `MARKUP = <[A-Za-z/!][^>]*>` is searched on the raw field before `one_line` caps it; `<a<a<a…` without `>` makes each start scan to the end.

## Goals / Non-Goals

**Goals:**

- Each approval the person gives covers what they saw: the order, the feed URLs, the login.
- No feature people use today goes away; where a step is added, the person can still reach the same result.

**Non-Goals:**

- Detecting that an order changed (fingerprints, screenshots at hold time): the medium half of SEC-105.
- A per-agent scope on anything: the browser and the sidecars cannot tell agents apart.
- Refusing other identity providers: Google is the only one lolloctl configures for Access.
- Escapes in `lolloctl`'s own output (`printable`): change `audit-and-editor-gaps`.

## Decisions

### 1. The freeze is a check in `_tab`, keyed by site

Add to the tasks service a map of pending checkout holds: site → (task id, hand-off id). `_tab(..., acting=True)` refuses when the tab's current site is held and either the tab's task is the held task, or the task loaded a kept sign-in for that site. `navigate` and `open_tab` with a URL refuse the same way on the target URL's site. `Task` gains `kept: frozenset[str]`, set from `initial_state()`'s second value.

The hold is added where `_checkout_gate` creates a checkout hand-off and removed when the hand-off leaves `pending` (answered, expired, task ended, withdrawn), from one place in `handoffs.py`'s finish path through a callback, so no exit is missed.

*Why by site, and only tasks that share the session:* a server-side cart is shared by every session of the account, so the held task's other tabs and any task with the kept sign-in can change it; a task without the sign-in has its own cookie jar and cannot. Freezing every task on that site would stop unrelated, signed-out browsing for no gain.

*Why reading stays allowed:* the agent needs snapshots to answer the person and to see the result after approval; reading changes no order.

*Alternative considered:* freeze the whole held task. Simpler, but an agent waiting on a checkout could not do anything else in the task, including research on other sites.

*Known gap:* a page on another site in the held task can still send a top-level navigation or form to the held site. Most shop cookies are `SameSite=Lax`, which a cross-site POST does not carry; the fingerprint work closes the rest. Stated in the browser guide.

### 2. Closing the held tab withdraws the hand-off

`close_tab` checks `controlled` itself instead of calling `_tab` with `acting=True`, so it is never refused by the freeze. When the closed tab holds a pending checkout, the hand-off ends with a new status `withdrawn` through `handoffs.py`, which lifts the freeze, and `wait_handoff` reports it. The person's page lists it as withdrawn.

*Why not a new MCP tool:* closing the tab is what an agent already does to give up on a page; a new tool would be another surface to review, for the same result.

### 3. News Radar confirms URLs per monitor

A new table `monitor_urls (monitor_id, url)` holds, for each monitor, the normalised URLs the person confirmed. Normalisation: scheme lower-cased, host IDNA-encoded and lower-cased, default port dropped, path and query kept, fragment dropped (one helper in `sites.py`).

- `confirm_monitor` stores the monitor's current URL set (and, as today, the sites).
- `monitor_put` on an active monitor: `entering` also holds when any URL of the new sources is not in that monitor's confirmed set. Removing sources or changing other settings keeps it active. Its notice is the same "Confirm monitor" notice.
- `source_put`: the hold condition becomes "the normalised URL changes and an active monitor reads this source" (today: "the new site is unconfirmed and an active monitor reads it"). The held-move mechanism, page routes and notice are reused; the notice and page say "a new URL" and show both URLs. Confirming a held change adds the new URL to every active monitor that reads the source, and its site to the confirmed sites.
- `confirm_view` returns (source, URL, site) triples, so the fingerprint covers URLs; the page shows them, hosts in punycode.
- Migration: on first start, every existing monitor's current URLs are inserted into `monitor_urls`, as the earlier migration seeded `confirmed_sites`.

*Why per monitor and not a stack-wide URL table:* a URL confirmed for one monitor should not let another monitor, possibly reporting into another conversation, start reading it unasked.

*Why only additions:* a monitor reading fewer URLs exposes less; asking for a tap there would teach the person to tap without reading.

*Alternative considered (the audit's):* fingerprint schedule, conversation and filters too. Rejected with the user: those change when and where a report goes, not what text enters it, and the person can change the conversation on the page.

### 4. The vault's refusal is one predicate, checked first

Replace `identity_provider_login` with two functions in `kinds.py`:

- `google_family(host)`: true for `gmail.com`, `googlemail.com`, `youtube.com`, and any host whose registrable part is `google.<tld>` or `google.<sld>.<cc>` (`google.com`, `google.co.uk`, `google.com.br`), subdomains included.
- `own_identity_login(kind, fields, allowed_users)`: true when (a) any of a login's websites is Google-family and its username normalised is empty or in `allowed_users`; (b) a login has no website and its username normalised is in `allowed_users`; or (c) any kind's notes or custom fields mention a Google-family host and contain an address that normalises into `allowed_users`.

Normalisation: trim and lower-case; for `gmail.com` and `googlemail.com`, drop dots and a `+` suffix in the local part and use `gmail.com`; for other domains, drop a `+` suffix. `allowed_users` is normalised the same way once at start.

`request` checks it right after the secret lookup, before the "share without asking" branch and before a pending request is created. The refusal is `{"status": "refused", "error": ...}` like the vault's other refusals, so the agent skill's handling does not change; the vault's audit log gets an entry. The approval page's existing warning stays for Google-family logins that the predicate does not refuse.

*Why "no website" and "no username" count:* an item imported without a URL, or a Google item with the username elsewhere, is the case the audit's test showed was missed; the person can unblock a non-Google item by adding its website. They count separately, never together: a login with neither a website nor a username is a password-only secret (an API key, a Wi-Fi password, a PIN) that people share with agents today, and refusing it would take that away.

*Why not refuse on the username alone:* people use their own address as the username on most sites; that would refuse ordinary logins.

### 5. One cleaner, in `lollo_common.text`

`one_line` drops, after mapping controls to spaces: U+E0000–U+E007F except inside an emoji tag sequence (U+1F3F4, then tag letters and digits, then U+E007F); U+202A–U+202E and U+2066–U+2069; private-use areas (U+E000–U+F8FF, planes 15 and 16); noncharacters (U+FDD0–U+FDEF and every U+xFFFE/U+xFFFF). Kept: U+200C, U+200D, U+200E, U+200F, U+061C. The browser's `_one_line` calls it (keeping its own limit). Gmail triggers' multi-line `_CONTROL` gets the same dropped set.

*Why drop rather than escape:* this text goes to models and pages, where an escape is noise; `lolloctl`'s operator views escape instead (other change).

### 6. News Radar's markup check is linear and bounded

`MARKUP` becomes `<[A-Za-z/!][^<>]*>`: a candidate stops at the next `<`, so the scan is linear. `_plain` reads at most `MAX_DECODE` characters (64 KiB, far above `MAX_SUMMARY`), before the search and the HTML parse. `one_line` still caps the result.

*Alternative considered:* a worker process with a time budget for extraction. Heavier, and not needed once the one quadratic pattern is gone.

## Risks / Trade-offs

- [An agent stuck on a frozen site] → it can close the held tab (withdraw), end the task, or wait; the tool's refusal says so.
- [The freeze misses a cross-site submit from another tab] → stated in `docs/browser.md`; fingerprints are the follow-up.
- [More News Radar confirmations] → only for new URLs on active monitors; repairs that keep the URL stay unattended; the notice is sent once per wait.
- [A Google-family list that misses a domain] → the list sits in one function with tests; the warning still covers what the refusal misses.
- [A person who wants an agent to type their Google password] → not possible any more; the hand-off is the way, and the refusal says so.
- [Dropping a character someone's text needs] → the kept set is tested with Persian, Hebrew and emoji samples.

## Migration Plan

- Browser: nothing stored changes.
- News Radar: one schema migration that adds `monitor_urls` and seeds it from current monitors; existing monitors keep reporting.
- Vault: nothing stored changes; pending requests live in memory and do not survive the restart the upgrade causes.
- Rollback: the previous images ignore `monitor_urls`.
