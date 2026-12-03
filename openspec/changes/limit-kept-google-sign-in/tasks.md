# Tasks

Before starting, read the "Rules" of `browser/README.md` and "Writing docs" in `CONTRIBUTING.md`. `tests/run-sidecar.sh browser` and `tests/run-browser-acceptance.sh` need Docker: do not run them on a host with live stacks; use a separate VM.

## 1. Questions to settle first

- [ ] 1.1 With a throwaway Google account in a local, non-production stack, sign in to one real site through "Sign in with Google" and list every `google.com` host and path the flow requests. Compare with the allow-list in `design.md` decision 2 and correct the list there if a path is missing. Record no account name, cookie or token. Verify: `design.md` decision 2 states the confirmed list and the open question on `apis.google.com/js/` is closed.
- [x] 1.2 Write a unit test with a fake context that redirects an allowed URL to a limited host, and note whether the route handler is called for the second hop in the pinned Playwright. Verify: the open question in `design.md` is answered in one line; the landing check of 3.3 is kept either way.

## 2. The setting

- [x] 2.1 In `sessions.py`, add `whole_account` to `SiteSetting` and to what `_update` stores, and add `set_whole_account(site, on)`: refuse a site that is not an identity provider, refuse `on` for a site that is not kept. Clear it in `set_keep_signed_in(site, False)`, `forget` and `forget_all`. Verify: `tests/run-sidecar.sh browser -k sessions` passes.
- [x] 2.2 Add the allow-list constant beside `IDENTITY_PROVIDER_SITES` (hosts, path prefixes, authorisation paths, identity scopes) and a pure function `identity_provider_verdict(method, url) -> None | "host" | "scope"`. Verify: unit tests in `test_units.py` cover `accounts.google.com`, `www.google.com/recaptcha/`, `mail.google.com`, a host that only ends in `google.com` without the dot, mixed case, a trailing dot, an authorisation URL with identity scopes, one with a mail scope, one without `scope`, and a POST.
- [x] 2.3 Make `initial_state()` also return the loaded identity provider sites whose `whole_account` is off; update its callers. Verify: `test_sessions.py` covers kept and limited, kept and permitted, not kept, and settings written without the key.

## 3. Enforcement in a task

- [x] 3.1 In `start_task`, when the limited set is not empty, add the request route and `route_web_socket` to the context before the first page opens; abort on a verdict, continue otherwise. Keep `context_options` unchanged (never a `proxy` key). Verify: `test_tools.py` asserts the route is added only for a limited task and that the recorded `new_context` call is unchanged.
- [x] 3.2 Report a refusal: the navigation tools return the refusal through `_refuse` with the text of `design.md` decision 7; a refused sub-request adds one tab note per host. Verify: `test_tools.py` asserts the text names the Sites page and no setting key.
- [x] 3.3 In the `framenavigated` hook, for a limited task, send a tab whose frame landed on a limited host to `about:blank`; make the tools that read a tab refuse while a frame is on a limited host. Verify: a test where the fake page lands on `mail.google.com` shows no tool returns its content.
- [x] 3.4 Audit: `identity_provider_limited` with task, host and reason, once per host and reason per task; `limited_sites` on `task_started`. Verify: a test asserts the record has no query string and that a repeated request adds no second record.

## 4. The page

- [x] 4.1 In `templates/sites.html`, replace the identity provider warning with the first text of `design.md` decision 6, and add the whole-account switch to an identity provider's row, shown only while the site is kept. No script. Verify: `test_page.py` asserts a `shop.test` row has no such switch.
- [x] 4.2 In `page.py` `site_save`, add the confirm step for turning `whole_account` on, with the second text; save through `set_whole_account`; record `setting_changed`. Turning it off needs no confirmation. Verify: update `test_keeping_the_identity_provider_asks_first` for the new text, and add tests for: confirm not ticked saves nothing; ticked saves; unkeeping clears it; a POST that sets it for `shop.test` is refused.
- [x] 4.3 Check that no MCP tool lists or changes the setting. Verify: a test in `test_tools.py` asserts no tool schema or result holds `whole_account`.

## 5. Acceptance

- [x] 5.1 In `browser/acceptance/`, add a case with a local stand-in for the provider (a sign-in host, a "mail" host under the same registrable domain, a site that signs in through it): with a kept state and the limit on, the site signs in, the mail host does not load, a redirect from the sign-in host to the mail host shows no content, and an authorisation request with a wider scope is refused; with the whole account permitted, the mail host loads. This needs the provider site to be settable for the test without changing production defaults. Verify: `tests/run-browser-acceptance.sh` passes on a host without live stacks.

## 6. Docs

- [x] 6.1 `docs/browser.md`: rewrite the lines on keeping `google.com` (what it gives, the limit, the switch, what the limit does not cover: sites reached through Google sign-in, Google's services on other domains, hand-off sign-ins), and add the behaviour change for stacks that already keep it. Keep the file name and the headings that `lolloctl` cites. Verify: `node scripts/check-doc-links.mjs` reports 0 problems.
- [x] 6.2 `browser/README.md`: update "The identity provider's site asks first" under "Tasks, sessions and kept sign-ins", add the limit with its two layers and its tests, and add a line to "Rules" that the limit is the service's and never the engine's or a context `proxy`. Update the folder's diagram only if it shows request handling. Verify: `node scripts/check-doc-links.mjs` reports 0 problems.
- [ ] 6.3 Add the behaviour change to `release/NOTES.md` if a release is being prepared; otherwise note it in the pull request description. Verify: the text names the switch and where it is.

## 7. Integration checks

- [x] 7.1 Run `tests/run-sidecar.sh browser` and `tests/run-browser-acceptance.sh` (away from live stacks), and `node scripts/check-doc-links.mjs`. Verify: all pass.
- [x] 7.2 Run `openspec validate limit-kept-google-sign-in --strict`. Verify: it passes.
- [x] 7.3 Review the staged diff for real names, domains, ids or paths (`CONTRIBUTING.md`, "Sensitive data"). Verify: only the placeholders appear.

## Workflow follow-up

- Archive this change after review.
