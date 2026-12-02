# Tasks

Before starting a group, read the "Rules" section of the folder README it touches (`browser/`, `news-radar/`, `vault/`, `lollo-common/`). The sidecar suites need Docker: never run them beside live stacks; use a separate Colima VM.

## 1. Browser: freeze while a checkout is held (SEC-105)

- [ ] 1.1 In `browser/service/src/lollo_browser/tasks.py`, add `kept: frozenset[str]` to `Task`, set from the second value of `sessions.initial_state()` in `start_task`. Verify: a `test_checkout.py` case shows a task started with a kept site carries it, and one without carries an empty set.
- [ ] 1.2 Keep the pending checkout holds (site → task id and hand-off id): add one where `_checkout_gate` creates a checkout hand-off; remove it when the hand-off leaves `pending`, through a callback from the single finish path in `handoffs.py` (answer, approve, expiry, task end, withdrawal). Verify: unit tests that each of those five exits removes the hold.
- [ ] 1.3 In `_tab(..., acting=True)`, refuse when the tab's current site is held and the tab's task is the held task or has the site in `kept`; the message says a checkout on that site waits for the person and that closing the held tab withdraws it. Apply the same check to the target URL in `navigate` and `open_tab`. Leave `snapshot`, `screenshot`, `scroll`, `wait_handoff` and `request_handoff` unchanged. Record each refusal in the audit log. Verify: `test_checkout.py` cases for typing and clicking on the held tab, on a second tab of the same task, a `navigate` and an `open_tab` to the site, a second task with the kept sign-in (refused) and without it (allowed), reading tools on a frozen tab (allowed), and a tab on another site (allowed).
- [ ] 1.4 Make `close_tab` check only `controlled`, not the freeze, and when the closed tab holds a pending checkout, end its hand-off with a new status `withdrawn` (`handoffs.py`), which removes the hold; `wait_handoff` returns it with a message that a new checkout makes a new hand-off. The hand-off page shows it as withdrawn with no approve button. Verify: `test_checkout.py` closes the held tab, then `wait_handoff` answers `withdrawn`, approving raises the "can no longer be approved" error, and acting on the site is allowed again; `test_page.py` renders the withdrawn state.
- [ ] 1.5 Update `docs/browser.md` (the checkout section: the freeze, what still works, closing the tab to withdraw, the cross-site gap) and `browser/README.md` (Rules and the checkout description, with the `withdrawn` status). Verify: `node scripts/check-doc-links.mjs` reports 0 problems and `tests/run-sidecar.sh browser` passes.

## 2. News Radar: confirmation covers URLs (SEC-107)

- [ ] 2.1 Add a URL normaliser in `news-radar/src/lollo_news_radar/sites.py` (scheme and host lower-cased, host IDNA-encoded, default port dropped, path and query kept, fragment dropped) and `spec_urls(spec)`. Verify: unit tests in `test_confirm.py` for a mixed-case host, a Cyrillic look-alike host (punycode), `:443` on `https`, and a fragment.
- [ ] 2.2 In `store.py`, add the `monitor_urls (monitor_id, url)` table with a migration that seeds it from every existing monitor's current source URLs, and functions to read a monitor's set, add URLs, and delete a monitor's rows with the monitor. Verify: a `test_confirm.py` case opens a database from before the change and finds every active monitor's URLs confirmed, and the monitor still active.
- [ ] 2.3 In `service.py`: `confirm_view` returns (source, URL, site); `monitor_fingerprint` covers it; confirming a monitor stores its URL set; in `monitor_put`, an active monitor enters awaiting when any of its sources' URLs is outside its confirmed set, with the existing notice once. Verify: `test_confirm.py` cases for the attacker feed on a confirmed host (awaiting, one notice), a removed source (stays active), a schedule change (stays active), a source removed and re-added with the same URL (stays active), confirming adds the URL, and a stale fingerprint confirms nothing.
- [ ] 2.4 In `source_put`, hold any change of a monitored source's normalised URL (revert included), reusing `hold_spec`, the move routes and the notice; reword notice and tool answer to "a new URL". Confirming a held change adds the URL to every active monitor that reads the source and its site to the confirmed sites. A spec change that keeps the URL applies at once. Verify: `test_confirm.py` cases for a same-site URL change (held, one notice), a cross-site move (held, as before), a revert (held), a selector-only change (applied), an unused source (applied), and confirm and discard of a held change.
- [ ] 2.5 In `templates/index.html` and the notice text, show each source's normalised URL with the host in punycode, the URL before and after for a held change, and present the agent's name as the agent's claim. Verify: a `test_app.py` case renders a look-alike host as `xn--` and the before/after URLs.
- [ ] 2.6 Update `docs/news-radar.md` (what confirming covers, what waits for a tap and what does not) and `news-radar/README.md` (Rules, the `monitor_urls` table, the migration). Verify: `node scripts/check-doc-links.mjs` reports 0 problems.

## 3. News Radar: a linear field cleaner (SEC-119)

- [ ] 3.1 In `extract.py`, change `MARKUP` to `<[A-Za-z/!][^<>]*>` and make `_plain` read at most `MAX_DECODE` (64 KiB, in `config.py`) characters before searching and parsing. Verify: `test_extract.py` cleans `"<a" * 500_000` in under one second, `<p>Doors &amp; more</p>` still becomes `Doors & more`, and a field longer than `MAX_DECODE` is cut before decoding.
- [ ] 3.2 Run `tests/run-sidecar.sh news-radar` and the other commands in `news-radar/README.md`'s Build and test. Verify: all pass.

## 4. Vault: the person's own Google login (SEC-108 part 1)

- [ ] 4.1 In `vault/src/lollo_vault/kinds.py`, replace `IDENTITY_PROVIDER_SITES` and `identity_provider_login` with `google_family(host)`, an address normaliser (Gmail dots, `+` suffixes, `googlemail.com`) and `own_identity_login(kind, fields, allowed_users)` as in `design.md` decision 4; keep a predicate for the warning (a Google-family login not refused). Verify: unit tests in `test_service.py` for every scenario of the spec's "The person's own Google login is never shared with agents", plus `google.com.br`, a subdomain, and `notgoogle.com` (not Google-family).
- [ ] 4.2 In `service.py`, check `own_identity_login` right after the secret lookup in the request path, before the share-without-asking branch; refuse with the message of the spec's "The refusal tells the agent what to do instead"; write an audit entry with the secret's name and the purpose; send no notice. Verify: `test_service.py` cases for a pending request and for a field marked "without asking", each refused with nothing shared, an audit entry, and no push in `FakeTransport`.
- [ ] 4.3 In the secret's page template, say that agents never receive this secret's private fields and why, for a refused secret; keep the approval page's warning for the Google-family logins that are not refused. Verify: `test_app.py` renders the note on such a secret, not on an ordinary one, and the warning on another account's Google login.
- [ ] 4.4 Update `docs/vault.md` and `vault/README.md` (Rules and the identity-provider section): what is refused, how a person signs in to Google for an agent (a browser hand-off), and that other Google accounts keep the warning. Verify: `node scripts/check-doc-links.mjs` reports 0 problems and `tests/run-sidecar.sh vault` passes.

## 5. One cleaner for outside text (SEC-117)

- [ ] 5.1 In `lollo-common/src/lollo_common/text.py`, make `one_line` drop the characters in `design.md` decision 5, keeping emoji tag sequences, U+200C, U+200D, U+200E, U+200F and U+061C. Verify: tests in Gmail triggers' suite for a subject with hidden tag text, U+202E, a private-use character, a noncharacter, a Persian name with ZWNJ, a Hebrew subject with RLM, and the Scotland flag.
- [ ] 5.2 Make the browser's `_one_line` in `tasks.py` call `lollo_common.text.one_line`, and give Gmail triggers' multi-line `_CONTROL` in `app.py` the same dropped set. Verify: a `test_tools.py` case starts a task with tag characters in its purpose and finds none in the result or the audit log; a Gmail triggers case for a body line.
- [ ] 5.3 Update `lollo-common/README.md` with what `one_line` drops and keeps. Verify: `node scripts/check-doc-links.mjs` reports 0 problems.
- [ ] 5.4 Run the seven suites `lollo-common/README.md` lists (landing, vault, gmail-triggers, news-radar, code-server, browser, notifications). Verify: all pass.

## 6. Integration checks

- [ ] 6.1 Run `openspec validate person-confirms-agent-changes --strict`. Verify: it passes.
- [ ] 6.2 Review the staged diff for real names, domains, ids or paths before committing (`CONTRIBUTING.md`, "Sensitive data"). Verify: only the placeholders (`alfred`, `hal`, `example.com`, `shop.example.com`) appear.

## Workflow follow-up

- Archive this change after review.
