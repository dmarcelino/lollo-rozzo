# Design

## Context

See proposal.md for why. The pieces involved today:

- `service.py`'s `_clean_code` checks only type, NUL bytes, size and library names. `create_app` and `save_version` return `app_id`, `version`, `url`, `manage_url`, `live` and `message`.
- `static/sdk.js` is inlined first into every app document (`document.build`), so it runs before any of the app's scripts. It defines `window.lollo` and nothing else.
- The document's sandbox (`allow-scripts allow-forms`, never `allow-modals`) makes the browser ignore `alert`, `confirm` and `prompt`: `confirm` returns `false`, and the only trace is a console line nobody sees.
- `agent-skills/mini-apps/SKILL.md` is the one skill text. `lolloctl skills` copies a skill's whole folder as a tar. letta-code loads a `SKILL.md` at any depth, so the folder must never hold a second one.
- The agent's shell has `node` (letta-code runs on it). The agent in the test conversation used it on its own to check its script.

## Goals / Non-Goals

**Goals:**
- Tell the agent, in the same turn it saves, about code that cannot work in the sandbox.
- Turn a silent failure in the app into a message on screen.
- Give the agent one working pattern to copy for the most common shared app.

**Non-Goals:**
- Checking that the JavaScript is valid on the server: the service has no JS engine, and adding one for a lint is not worth the image size or the attack surface. The skill's `check-app.mjs` covers it on the agent's side.
- Sending an app's runtime errors to the agent or the shell. That would carry app-written text, and possibly data, to the model or to the shell's trusted area (Rules: "Agents write code, never touch data"; "The shell is the app's only channel").
- Refusing a save. A text check has false positives (`confirm(` inside a string, an `https://` link the app only shows), so it only warns.

## Decisions

### 1. A text check in its own module, run after `_clean_code`
`lint.py` exposes `warnings(html: str, libraries: list[str]) -> list[str]`. `create_app` and `save_version` call it after `_clean_code` accepts the file and put the list in the result as `warnings`. When the list is not empty, `message` gains one sentence: "N warnings: fix them, check the scripts with the mini-apps skill's check-app.mjs and save again."

A separate module, not more lines in `_clean_code`: `_clean_code` decides whether a save is refused, and `lint` never refuses. Keeping them apart keeps that line visible and lets the tests check every pattern on its own.

How it checks: regular expressions, each mapped to one fixed sentence. The checks on code (dialogs, network, storage, the libraries, scopes) read only the page's JavaScript: the bodies of its JavaScript `<script>` elements (no type, `module` or a JavaScript MIME type; JSON and templates are skipped) and its `on*` attribute values, so prose such as "tap to confirm (you can change it)" or "nothing is kept in localStorage" gives no warning. Outside addresses, frames and the title read the whole page. A name the app defines itself is not the browser's: dialogs and network skip `function confirm(...)` and a method `confirm(...) {` in an object or class, the very replacement the warning asks for, so the agent can clear every warning by fixing its code. A pattern that matches many times gives one warning, and a sentence never quotes the code it matched, except a `lollo.store` scope name, cut to 32 characters, which helps the agent fix it. Ordered as the proposal lists them.

- Dialogs: `\b(alert|confirm|prompt)\s*\(` not preceded by `.` or a word character other than `window.`.
- Network: `\bfetch\s*\(`, `XMLHttpRequest`, `new\s+WebSocket`, `new\s+EventSource`, `sendBeacon`.
- Outside addresses:
  - `(src|href)\s*=\s*["']?\s*(https?:)?//`, and `url\(\s*["']?(https?:)?//` and `@import` in the file. Plain anchors (`<a href="https://...">`) are included on purpose: tapping one navigates the frame, and the shell then closes the app.
  - Data and relative URLs never match.
- `<iframe\b`.
- `localStorage`, `sessionStorage`, `document.cookie`: an opaque origin throws `SecurityError` on all three.
- `<title\b` missing.
- Libraries: `htmPreact` without `preact`, `\bnew\s+Chart\s*\(` or `Chart\.` without `chart`.
- Scopes: every `lollo.store(` call whose argument is a quoted literal (single, double or backtick quotes) naming something other than `shared` or `mine`. A computed scope (a variable) is not checked.

Alternative considered: parsing with `html.parser` and checking only `<script>` contents. Rejected: event-handler attributes (`onclick="alert(...)"`) and styles count too, and the regexes are simpler to read and test.

### 2. The SDK draws the banner inside the frame
`sdk.js` gains, at load:
- `window.addEventListener("error", ...)` and `("unhandledrejection", ...)`, which push the message into the banner. For an SDK error the message is `kind: message`.
- `window.alert`, `window.confirm` and `window.prompt` replaced, as the requirements say.

The banner is one `<div>` added to `document.documentElement` on first use, not to `body`: an app that rewrites `body.innerHTML` would otherwise remove it. It is fixed at the bottom, styled inline with `all: initial` and a high `z-index`, so app CSS rarely changes it. It holds a close button and up to 3 lines, set with `textContent` and cut to 300 characters each. Its strings are in English, like the shell.

It is drawn in the frame, not the shell, because anything the shell shows is read as the shell speaking. An app could fill the banner with a fake sign-in prompt. Inside the frame, under the shell's "made by an agent" label, that is no worse than what the app can already draw. Shown by the shell, it would borrow the shell's authority. This adds no message to `CALLS`, no route and no change to the policy.

An app can still remove or hide the banner, or replace the handlers. That is fine: the banner is a debugging aid for honest apps, not a boundary.

Alternative considered: showing errors only to the owner (`whoami().role`). Rejected: it needs an async call before the first error can show, and invitees are the ones who hit a broken app and report it back.

### 3. The skill: short rules, one example
`SKILL.md` gains these points in the sections they belong to, each one or two lines:
- **Data:** identity, editors' reach, no live sync.
- **The file:** dialogs, `check-app.mjs`, warnings.

A "Before you save" block lists the check as a command:

```sh
node /root/.letta/skills/mini-apps/check-app.mjs app.html
```

`check-app.mjs` ships in the skill's folder and uses Node's built-ins only; Node is in the app-server, because letta-code runs on it. It parses each classic `<script>` with `vm.Script` and each module script with `node --check` on a `.mjs` copy, padded so the error's line is the HTML's, and skips other types. A first version took the scripts out with Python and ran `node --check` on a `.js` file: Node accepts a top-level `await` there (it detects a module) and a top-level `return` (CommonJS wraps the file), both errors in a browser's classic script, and a top-level `await` is the mistake a small model makes most. The block also says not to pipe a tool call through `head`.

`examples/rsvp.html` is about 150 lines of plain DOM, no library, so it shows the SDK and nothing else to learn:
- Each person's answer is one record in `shared` collection `answers`. Its id is derived from the email (`"p-" +` a short FNV-1a hash in hex), and the email itself is kept in the value. `put` with `rev: null` creates it, and a conflict there means the person already answered from another tab: the example loads the current record and shows it.
- The rest of the SDK, used correctly:
  - a conflict shown and retried by the person, not blindly: a save replaces the revision the form was filled from (kept apart from the latest one `onRefresh` read, which does not refill a form the person is typing in), so a newer answer from elsewhere is a conflict, never silently overwritten;
  - viewers see the answers and a note that they can't answer;
  - messages go in a status line;
  - `onRefresh` reloads;
  - the code escapes names before showing them.

A derived id, not "find my record in `list` by email": with `add`, a double tap or two tabs create two records for one person. A fixed id makes the second write a conflict the example handles. The hash is not a secret, and the email is in the value anyway.

The example is a file the agent reads and copies. `SKILL.md` points to it by its path in the skill directory. Once `mini-apps-per-person-store` lands, the example moves to that store, and the identity and editor lines change.

### 4. Tests
- pytest:
  - each warning, from a small HTML string;
  - a clean file gives `[]`;
  - warnings appear in both tools' results through MCP;
  - nothing about them is logged.
- `node --test` (`mini-apps/tests/sdk.test.mjs` or the existing `shell.test.mjs`): with a fake window and document, the SDK installs the handlers, `confirm` returns `false` and adds a line, text stays text, and the banner keeps at most 3 lines.
- The example:
  - `check-app.mjs` passes it, and fails a top-level `await` or `return` in a classic script and a bad module (`mini-apps/tests/check-app.test.mjs`, with the skill's folder mounted in the Node image);
  - `lint.warnings` returns `[]` for it;
  - it is opened in the README's browser check, which this change runs again because the SDK changed.

  To reach the example from the mini-apps test image, `tests/run-sidecar.sh mini-apps` mounts `agent-skills/mini-apps` read-only, as the vault's run mounts `agent-skills/`.

## Risks / Trade-offs

- [False positives teach the agent to ignore warnings] → Patterns are narrow, each sentence says why, and a clean example proves the normal case gives none.
- [An app's CSS or script hides the banner] → Accepted: it is a debugging aid. `all: initial`, the `<html>` parent and a high `z-index` cover the common cases.
- [Replacing `confirm` changes behaviour] → It returns `false`, as the sandbox already makes it. Only the banner is new.
- [The example's hash id collides for two emails] → 64 bits of FNV-1a for a handful of people. A collision shows up as a conflict, never as a silent overwrite, because every write carries its `rev`.
- [The skill grows and a small model reads less of it] → New lines stay short. The example carries the detail.

## Migration Plan

Nothing to migrate. Existing apps get the banner the next time their document is built, which is every load, since the SDK is inlined at serve time. An app that relied on `confirm` returning `false` behaves the same. Rollback: revert the image. Skills update with `lolloctl skills all`.

## Open Questions

- The banner's wording and look. It can be tuned in the browser check without changing the specs.
