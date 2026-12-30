# Tasks

## 1. The `each` scope in the store and service

- [ ] 1.1 Add `store.records_across` (an `each` collection across people, with `person`, ordered by id then person) and `store.person_size`; make `rows(people=...)` keep `shared` and `each` plus the listed people's `mine`, and make `people_with_data` count `mine` and `each`; verify with new `test_service.py` store cases
- [ ] 1.2 Add `each` to `SCOPES`, return `by` on `each` records (`Record.by`, the serialiser in `app.py`), make `list` read across people for `each` only, and keep `get`/`put`/`delete` on the caller's own; verify with pytest that two people's `me` records are separate, `get` is always one's own, `list` shows both with the right `by`, a `by` in the value or the arguments changes nothing, and `shared` and `mine` answers have no `by`
- [ ] 1.3 Let every role write its own `each` (`_writable` unchanged for `shared`), and add `MAX_EACH_PER_PERSON` (256 KiB) to `config.py`, checked in `put` with the app limit; verify with pytest that a viewer writes `each` but not `shared`, an editor cannot delete another's `each`, and one person over the limit gets `limit` naming it while others still write
- [ ] 1.4 Check that no log line carries `by` or an email from `each` writes; verify with a captured-log pytest case
- [ ] 1.5 Update `mini-apps/README.md`: Files, the rule "An `each` record changes only by its author" with its reason, the roles text, and "Shared apps change only when the owner publishes" (previews copy every `each`); and update the Mini Apps directive in `AGENTS.md` (viewers write only `mine` and their own `each`); verify `node scripts/check-doc-links.mjs` passes

## 2. Migrations, previews, export and delete

- [ ] 2.1 Make `service.export` write `each` with `id`, `by` and `value`; verify with pytest that the export holds every `each` record with its author, and no other person's `mine`
- [ ] 2.2 Prove steps keep authors: pytest for `rename_collection` and `rename_field` on `each` rows of two people, a collision checked per author, and a failing step leaving every `each` row as it was
- [ ] 2.3 Prove a draft with steps previews every person's `each` and throws the owner's preview writes away on publish; verify with pytest
- [ ] 2.4 Make the delete confirmation count people with `each` data; verify with the existing delete test extended to an app with only `each` data
- [ ] 2.5 Update `docs/mini-apps.md` (migrations and export cover `each`); verify `node scripts/check-doc-links.mjs` passes

## 3. The owner removes one person's entries

- [ ] 3.1 Add `service.remove_entries(app_id, email, target)` (owners only; `LIVE` and preview spaces; no snapshot); verify with pytest that it removes only that person's `each`, refuses a non-owner, and leaves `mine` and `shared` alone
- [ ] 3.2 Add the owner listener's confirmation page and POST under `/mini-apps/a/<id>/entries`, with Fetch Metadata and CSRF, and on the app's page list people with entries (email, count) with **Remove entries**, plus the sentence that people the app is shared with may see each other's emails; verify with `test_app.py` (CSRF and Fetch Metadata refusals, the apps listener has no such route, the count on the confirmation, revoking a grant keeps entries)
- [ ] 3.3 Confirm no MCP tool removes entries or reads `by`; verify with the existing tool-list test
- [ ] 3.4 Update `docs/mini-apps.md` (friends can answer as viewers; their emails show; how to remove a person's entries) and the flow diagram if it shows roles; verify `node scripts/check-doc-links.mjs` passes

## 4. The SDK comment, skill and example

- [ ] 4.1 Update `sdk.js`'s header comment for `each` and `by`; verify the node tests still pass (`node --test 'mini-apps/tests/*.test.mjs'`)
- [ ] 4.2 Move `agent-skills/mini-apps/examples/rsvp.html` to `each.put("answers", "me", ...)`, with viewers answering, typed names shown and `by` kept; verify it passes the skill's `check-app.mjs` and `lint.warnings` gives `[]` (the pytest case from `mini-apps-agent-feedback`)
- [ ] 4.3 Update `agent-skills/mini-apps/SKILL.md`: the three scopes, `each` for one-answer-per-person apps, `by`, that authors' emails are visible and the agent tells the person, and identity by `whoami().email` or `by`; verify the text stays generic and `tests/run.sh test_skills_` passes

## 5. Integration checks

- [ ] 5.1 Run every check in `mini-apps/README.md#build-and-test` and `agent-skills/README.md#build-and-test`, plus `node scripts/check-doc-links.mjs` and `openspec validate mini-apps-per-person-store --strict`; all pass
- [ ] 5.2 Re-run the README's browser check with the example: an owner and a viewer both answer, each sees the other's answer with its `by`, the viewer's `put` on `shared` is refused, and **Remove entries** removes the viewer's answer; update "Last run" and the table
- [ ] 5.3 Try it on the `lollito` test stack per `tests/local-stack.md`: ask the agent for an availability poll, share it with a second address as a viewer, and check that both can answer and neither can remove the other's answers; note the outcome in the change

## Workflow follow-up

- Archive `mini-apps-agent-feedback` before this change, so this change's `agent-tools` delta applies on top of it.
- Release notes: removing `each` entries is needed before rolling the image back past this change.
- Archive `mini-apps-access-requests` before this change too: both modify "Owner deletes an app" in `mini-apps/sharing`, and the one archived second replaces the other's text. Once it is archived, rewrite this change's block from the current spec (it adds "on the lollo host" and "requests") and add only `each`. `openspec validate` does not catch this.
