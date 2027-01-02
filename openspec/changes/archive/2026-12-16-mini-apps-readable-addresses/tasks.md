# Tasks

`tests/run.sh` needs GNU tools: run it on Linux or in CI. `tests/run-sidecar.sh` needs Docker, on an engine that runs no live stack. Before starting, read the "Rules" of `mini-apps/README.md` and `agent-skills/README.md`, and "Writing docs" in `CONTRIBUTING.md`.

## 1. Documents served unaltered

- [x] 1.1 In `mini-apps/tests/test_app.py`, add a test that an app whose HTML holds `hal@example.com` in a paragraph is served from `/a/<id>/doc` with that text unchanged and a `Cache-Control` holding both `no-store` and `no-transform`; then make `app_document` in `app.py` send `no-store, no-transform` (design decision 1). Verify: the test fails before the change to `app.py` and passes after, in `tests/run-sidecar.sh mini-apps`
- [x] 1.2 Measure the built document for a small page with no library, with `chart`, and with both libraries, plain and gzipped, in the service's `test` image, where the real libraries are. Verify: the six sizes are in hand for 1.3
- [x] 1.3 Add the rule "App documents reach the browser as built" to `mini-apps/README.md` (the header, why not the comments, the lost compression with the sizes from 1.2, the test), and a short clause to the Mini Apps directive in `AGENTS.md`; extend the `[email protected]` row in `docs/operations.md` to say current releases cover Mini Apps too, and that a Configuration Rule must also name the apps hostname. Verify: `node scripts/check-doc-links.mjs` reports 0 problems

## 2. Guidance for agents

- [x] 2.1 Add `MAILTO` and `SAY_MAILTO` to `mini-apps/src/lollo_mini_apps/lint.py`, after the outside-address check (design decision 3), with cases in `test_lint.py`: double-quoted, single-quoted, unquoted and upper-case links in markup; `href=${"mailto:" + x}`, a backtick template and `a.href = 'mailto:...'` in a script; two links giving one warning; and prose with an address and the word `mailto:` giving none. Verify: `tests/run-sidecar.sh mini-apps` passes, including the existing test that the skill's example gives no warnings
- [x] 2.2 Add the bullet on email addresses to "The file" in `agent-skills/mini-apps/SKILL.md` (design decision 4), in generic text with no real address. Verify: `tests/run.sh test_skills_` passes
- [x] 2.3 Add email links to the warnings the guide lists in `docs/mini-apps.md`, and to the `lint.py` row in `mini-apps/README.md`'s Files. Verify: `node scripts/check-doc-links.mjs` reports 0 problems

## 3. Integration checks

- [x] 3.1 Run every check in `mini-apps/README.md#build-and-test` and `agent-skills/README.md#build-and-test`, the full `tests/run.sh` and `node scripts/check-doc-links.mjs`. Verify: all pass
- [x] 3.2 In Chrome, with the README's browser check set-up, open an app that shows an address as text and as a `mailto:` link. Verify: the text can be selected, what a click on the link does matches what the skill, the warning and the spec say, and the README's table has a row for it with the Chrome version and date
- [ ] 3.3 With a person, on a stack behind a real Cloudflare zone with Email Address Obfuscation on: open an app saved before the update whose HTML holds an address. Verify: the address shows as written, the frame's source has no `/cdn-cgi/l/email-protection` link and no `email-decode` script; note the outcome here. The same visit can settle the open task 4.2 of `opt-out-of-email-obfuscation` (the lollo pages)
