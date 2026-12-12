# Tasks

## 1. Save warnings

- [x] 1.1 Add `mini-apps/src/lollo_mini_apps/lint.py` with `warnings(html, libraries)` covering every pattern in design decision 1, one fixed sentence per kind, ordered as in the proposal; verify with new pytest cases in `mini-apps/tests/test_lint.py`, one per kind plus a clean file giving `[]`, a repeated pattern giving one warning, a computed `lollo.store(name)` giving none, and a scope name cut to 32 characters
- [x] 1.2 Call it from `create_app` and `save_version` in `service.py` after `_clean_code`, add `warnings` to both results, and add the one-sentence hint to `message` when the list is not empty; verify with `test_service.py` cases for both calls, with and without warnings, and that a refused save still returns no warnings
- [x] 1.3 Check the MCP tools pass `warnings` through unchanged, and that nothing about warnings reaches the logs or the versions page; verify with `test_app.py`: `test_tools_create_save_and_read` reads `warnings`, and a captured log of a save with warnings holds no warning text or code
- [x] 1.4 Document it: `mini-apps/README.md` (the `lint.py` row in Files; a rule "Warnings warn, never refuse, and are never kept or logged" under "Agents write code, never touch data or control"), `docs/mini-apps.md` (that the agent is told about code that cannot work); verify `node scripts/check-doc-links.mjs` passes

## 2. Errors inside the app

- [x] 2.1 Extend `mini-apps/src/lollo_mini_apps/static/sdk.js` with the banner (on `<html>`, `all: initial`, close button, at most 3 lines of 300 characters, `textContent` only), the `error` and `unhandledrejection` handlers (`kind: message` for SDK errors), and the replaced `alert`, `confirm` (returns `false`) and `prompt` (returns `null`); confirm the SDK still holds no `</script` or `<!--` (`Libraries` refuses to start otherwise) by running the pytest suite
- [x] 2.2 Add node tests next to the SDK's existing ones in `mini-apps/tests/shell.test.mjs`: handlers installed, `confirm` returns `false` and adds a line, `alert` shows its text, a message with markup creates no element, at most 3 lines kept, close hides it and a new error opens it again; verify `node --test 'mini-apps/tests/*.test.mjs'` passes
- [x] 2.3 Update the SDK's header comment, `mini-apps/README.md` (Files row for `sdk.js`; a sentence under "The shell is the app's only channel" that the banner is drawn in the frame and the shell shows nothing an app sends about errors), and `docs/mini-apps.md` (what the banner is, that it shows inside the app, and to copy its text to the agent); verify `node scripts/check-doc-links.mjs` passes

## 3. The skill and its example

- [x] 3.1 Write `agent-skills/mini-apps/examples/rsvp.html` as design decision 3 describes (plain DOM, `shared` collection `answers`, the id derived from the email, the email in the value, conflict handling, the viewer note, a status line, `onRefresh`, escaped names, a `<title>`, no dialogs); verify `check-app.mjs` passes it, and that it holds no `SKILL.md` and no real names, emails or domains
- [x] 3.2 Update `agent-skills/mini-apps/SKILL.md` with the points in design decision 3 (identity, dialogs, no live sync, editors' reach, warnings, the "Before you save" block with `check-app.mjs`, not piping through `head`) and a pointer to `examples/rsvp.html` by its path in the skill directory; verify the text stays generic, and that `tests/run.sh test_skills_` passes and installs the example with the skill
- [x] 3.3 Make `tests/run-sidecar.sh mini-apps` mount `agent-skills/mini-apps` read-only, and add a pytest case that `lint.warnings` gives `[]` for the example; verify `tests/run-sidecar.sh mini-apps` passes
- [x] 3.4 Note the `node` the skill now relies on in the app-server under `agent-skills/README.md`'s "Upstream seams" and in CONTRIBUTING.md's upstream seams; update the README's Files list if it names skill files; verify `node scripts/check-doc-links.mjs` passes

## 4. Integration checks

- [x] 4.1 Run every check in `mini-apps/README.md#build-and-test` and `agent-skills/README.md#build-and-test` (`tests/run-sidecar.sh mini-apps`, `node --test 'mini-apps/tests/*.test.mjs'`, `tests/run.sh mini_apps`, `tests/run.sh test_skills_`, `node --test tests/mcp-servers.test.mjs`), plus `shellcheck -x tests/run-sidecar.sh` and `node scripts/check-doc-links.mjs`; all pass
- [x] 4.2 Re-run the README's browser check, because the SDK changed: add the example app and a probe that throws, rejects and calls `alert`/`confirm`/`prompt`; record that the banner shows inside the frame, `confirm` returns `false`, the shell shows nothing new, and the example answers, conflicts and refreshes; update the "Last run" line and table
- [ ] 4.3 Try it on the `lollito` test stack per `tests/local-stack.md` (never beside a live stack): ask the agent for a small poll app and check that a save with `alert` in it returns warnings, and that the agent fixes them and copies the example's identity pattern; note the outcome in the change
