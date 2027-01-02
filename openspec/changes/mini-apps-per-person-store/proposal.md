# Proposal

## Why

The most common reason to share a Mini App with friends is to collect one answer from each of them: an availability poll, an RSVP, a sign-up sheet, a vote. Mini Apps has two scopes, and neither fits:

- `mine` is private to each person, so nobody sees the others' answers.
- `shared` is one set for the whole app, and only editors and the owner write it. So every participant must be an editor, and an editor can change or delete every record, everyone else's answers included.

In the first real test, the owner asked the agent to remove a "clear all data" button because friends could wipe each other's answers. The agent removed the button, but every friend could still do it from the browser's developer tools.

The app also has to work out which record is whose. In that test the agent got this wrong twice, matching the signed-in email against a name people typed, before it built its own token scheme. The service already knows who is signed in, so it can answer that itself.

## What Changes

- **A third scope, `each`** (`lollo.store("each")`): every person's own records, readable by everyone who can open the app.
  - `list` returns every person's records in a collection, each with `by`, its author's email, which the service stamps.
  - `get`, `put`, `add` and `delete` act only on the caller's own records, so `each.get("answers", "me")` is always the caller's own answer.
- **Everyone with access writes their own `each` records**: viewers, editors and the owner alike. Nobody writes or deletes another person's through the SDK, the owner included.
- **The owner removes one person's entries on the app's page**, for example a stranger's spam after an access request. Revoking a grant keeps that person's entries until the owner removes them.
- **Each person's `each` records have limits of their own**, in size and in number, so one viewer cannot fill the app's data limit and stop everyone else from answering, or slow the service down with a great many tiny records.
- **Migrations, previews, snapshots, restore, export and delete cover `each`** as they cover `mine`:
  - steps apply to every person's `each`;
  - a preview copies every person's `each`;
  - export holds every `each` record with its author;
  - deleting an app counts the people with `each` data.
- **The skill and its example move to `each`.** The example's RSVP keeps one record per person with the fixed id `me`, and lets friends answer as viewers. The skill tells the agent that answers in `each` show their author's email to everyone with access.
- **People see each other's emails.** An `each` record shows its author's email to everyone who can open the app. The guide and the sharing section of the app's page say so.

Not in this change: a person editing someone else's entry, anonymous entries, hiding authors from other participants, and live sync.

## Capabilities

### New Capabilities

None. The scope belongs to `mini-apps/data`.

### Modified Capabilities

- `mini-apps/data`: a third scope, `each`, readable by all, written only by its author, stamped with the author, with a per-person limit, and included in export.
- `mini-apps/sharing`: viewers also write their own `each` records. The owner can remove one person's entries. Deleting an app removes `each` too.
- `mini-apps/versions`: migration steps, preview copies and snapshots include every person's `each`.
- `mini-apps/agent-tools`: the skill teaches `each` for one-answer-per-person apps, and that authors' emails are visible to everyone with access.

## Impact

- **Code:** `mini-apps/src/lollo_mini_apps/`:
  - `service.py`: `SCOPES`, `_writable`, `list` across people with `by`, own-only `get`/`put`/`delete`, the per-person limit, `export`, `delete_entries`;
  - `store.py`: `rows`' filter, records across people, per-person size;
  - `steps.py`: rows already carry scope and person;
  - `app.py` and `templates/manage.html`: remove one person's entries;
  - `config.py`: the per-person limit;
  - `static/sdk.js`: header comment only, since the scope is an argument.

  The shell's `CALLS` and `ARGS` do not change. `agent-skills/mini-apps/` gets `SKILL.md` and `examples/rsvp.html`.
- **Rules:** `mini-apps/README.md` gains a rule that an `each` record changes only by its author. The roles rule and the preview rule change. The AGENTS.md and CLAUDE.md directive for Mini Apps gains "viewers write only `mine` and their own `each`".
- **Tests:** `tests/run-sidecar.sh mini-apps` (roles per scope, `by` stamped and never taken from the app, own-only writes, the per-person limit, migrations, preview, export and delete with `each`, removing one person's entries); the README's browser check, since an SDK scope is new.
- **Docs:** `docs/mini-apps.md` (the three scopes; that friends can answer as viewers; that their emails show), `mini-apps/README.md`, the Mini Apps flow diagram if it shows roles.
- **Depends on:** `mini-apps-agent-feedback`, whose skill text and example this change updates.
- **Data:** no table change. Existing apps have no `each` records, so nothing migrates.
