# Proposal

## Why

A first real test, an availability poll asked of an agent on a small local model, took five versions to work. Three problems in Mini Apps made it worse, and none of them was the model's alone:

- **Mistakes the skill already warned about went unnoticed.** Version 1 used `alert` and `confirm`. The sandbox blocks modal dialogs, so the browser ignored every call: errors vanished, and the person saw only "the buttons don't work". The service accepted the file without a word, although it could have spotted the problem.
- **Failures were silent.** The app's script failed on every click, and neither the app nor the shell showed anything the person could pass back to the agent.
- **The skill left the hard parts unsaid.** It did not say how to tell people apart, so the agent matched the signed-in email against a name the person typed, twice. It did not say there is no live sync (the agent promised "real time"). And it did not say that editors can change or delete everyone's shared data (the agent removed a "clear all" button and told the person no one could wipe the data any more).

An agent learns most in the turn it saves. These changes put the right information there, and in the app, at little cost.

## What Changes

- **Saves report likely problems.** `app_create` and `app_save_version` return `warnings`, a list of short sentences, when the HTML holds something that cannot work in the sandbox:
  - `alert`, `confirm` or `prompt`;
  - network calls (`fetch`, `XMLHttpRequest`, `WebSocket`, `EventSource`, `sendBeacon`);
  - an outside address in `src`, `href`, a CSS `url()` or an `@import`;
  - an `<iframe>`;
  - `localStorage`, `sessionStorage` or `document.cookie`;
  - no `<title>`;
  - `htmPreact` or `Chart` used without its library;
  - a `lollo.store(...)` scope other than `shared` or `mine`.

  Warnings never refuse a save, are never stored, and are never logged.
- **Errors show inside the app.** The SDK shows a small banner at the bottom of the app's frame:
  - when the app's script throws an error it does not catch;
  - when a promise fails and nothing handles it, which includes an SDK call the app did not catch;
  - when the app calls `alert`, `confirm` or `prompt`.

  The SDK replaces those three functions. `alert` shows its message in the banner. `confirm` says the app asked for a confirmation it cannot show, and returns `false`, as the sandbox already makes it. `prompt` returns `null`. The banner stays inside the app's frame, never in the shell, so app-written text never appears where the shell speaks.
- **The skill fills in what is missing:**
  - Tell people apart by `whoami().email`, never by a typed name.
  - `alert`, `confirm` and `prompt` don't work: show messages in the page.
  - There is no live sync: say so to the person.
  - Editors can change or delete everyone's `shared` data: tell the person before they share with editors.
  - Before every save, check the app's scripts with the skill's `check-app.mjs`, which parses each as the browser will.
  - Read the save's `warnings`, fix them and save again.
  - Don't cut the tool's output short (`| head`), because errors come last.
- **A worked example in the skill's folder**, `examples/rsvp.html`: an RSVP where each person answers once, with their record found by their email. It shows the SDK used correctly: conflicts handled, messages in the page, and editing hidden from viewers. Agents can copy and adapt it.

Not in this change: a per-person store that viewers can write (a separate change, `mini-apps-per-person-store`), running an app's script on the server, and showing an app's errors in the shell or to the agent.

## Capabilities

### New Capabilities

- `mini-apps/app-errors`: how a running app's failures reach the person: uncaught errors, failed promises and blocked dialogs are shown in a banner inside the app's frame.

### Modified Capabilities

- `mini-apps/agent-tools`: saves return warnings about code that cannot work in the sandbox. The skill also teaches telling people apart by email, that there is no live sync, what editors can do, checking the script before saving, and the worked example.

## Impact

- **Code:** `mini-apps/src/lollo_mini_apps/` (a new `lint.py`; `service.py` adds `warnings` to the create and save results); `static/sdk.js` (the banner, the error handlers and the three replaced dialogs); `agent-skills/mini-apps/` (`SKILL.md` and the new `examples/rsvp.html`).
- **Tests:** `tests/run-sidecar.sh mini-apps` (pytest for each warning, for a clean file and for the example; `node --test` for the SDK's banner and dialogs); `tests/run.sh test_skills_` (the example is installed with the skill).
- **Docs:** `docs/mini-apps.md` (the banner, and that warnings reach the agent), `mini-apps/README.md` (files, a rule on warnings, the browser check re-run because the SDK changed), `agent-skills/README.md` if its list of files changes.
- **No change** to the document's policy, the shell's calls, roles, data or the MCP tool list.
