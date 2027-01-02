# Design

## Context

See proposal.md for why. How data is kept today:

- `records` is keyed by `(app, space, scope, person, collection, id)`:
  - `shared` rows have `person = ""`;
  - `mine` rows have `person` set to the writer's lower-cased email;
  - `scope` has no CHECK constraint.
- `service.SCOPES = ("shared", "mine")`. `_where` refuses other names. `_writable` refuses viewers on `shared`.
- `list`, `get`, `put` and `delete_record` choose `person` as `""` for `shared` and the caller's email otherwise.
- `store.rows(people=...)` keeps `shared` and the listed people's rows. It feeds previews (the owners) and export (the caller).
- `steps.apply` works on `Row(scope, person, collection, id, value)` and checks `rename_collection` collisions per `(scope, person)`, so it handles any per-person scope already.
- `store.people_with_data` counts distinct `person` in `mine` only. The delete confirmation and snapshots use it.
- `app.py:113` sends a record to the shell as `{id, rev, value}`. The shell's `CALLS` and `ARGS` pass any `scope` string through.
- Change `mini-apps-agent-feedback` adds the skill's identity text and `examples/rsvp.html`. This change edits both, so it lands after that one is archived.

## Goals / Non-Goals

**Goals:**
- A viewer can add their own answer, and nobody but its author can change it.
- "Which record is mine" and "who wrote this" are answered by the service, never by the app.
- No new SDK call, shell message or table.

**Non-Goals:**
- Records several people may edit with per-record rights (an ACL in `shared`).
- Hiding authors from each other, or anonymous answers.
- A per-person limit for `mine`. It is unchanged here, and a later change can share the same mechanism.

## Decisions

### 1. `each` is a per-person scope like `mine`, but `list` reads across people
Rows are `scope = 'each'`, with `person` set to the author's lower-cased email, the same key `mine` uses. So:
- `get`, `put` and `delete` keep using the caller's email as `person`, which makes "own only" a property of the address, not a check someone could forget;
- `list` on `each` alone drops the `person` filter. A new `store.records_across(app, space, scope, collection)` orders by `id` then `person`, and returns `person` too. `MAX_LIST` still caps the result.

Alternative: author-stamped records inside `shared`, with a rule that only the author may write each one. Rejected:
- ids would be global, so two people's `me` collide and apps have to find "mine" in a list, which is the very problem we are fixing;
- `shared` would gain a second rule set, with roles and authors mixed per record.

Alternative: `each.get(collection, id, by)` to read one other person's record. Deferred: `list` covers the uses we know, and the address stays one's own everywhere but `list`.

### 2. `by` is a field of the record, not of its value
`Record` gains an optional `by`. `app.py`'s record serialiser adds `"by"` for `each` records only, so `shared` and `mine` answers are unchanged. `by` comes from the row's `person`, never from the app: `put` takes no author argument, and a `by` inside the value is ordinary data. Logs never carry it (the rule on emails).

Alternative: an opaque per-app person id, plus a display name the person types. Rejected for now:
- the owner needs to know who wrote what to remove spam;
- apps would go back to trusting a typed name;
- the email is what sharing and access requests already show the owner.

The cost is that participants see each other's addresses. The page and the guide say so, and the skill tells the agent to tell the person.

### 3. Writes: everyone with access, own records only
`_writable` refuses only viewers on `shared`. `each` passes for every role, and `mine` stays as it is. Previews with steps are the owner's only, as today. A person with no grant never reaches the API (`view` refuses), so access requests are unaffected until the owner approves. Then a viewer can add entries, which is why the owner can remove them (decision 5).

### 4. A per-person limit
`config.MAX_EACH_PER_PERSON = 256 * 1024`. In `put` on `each`, the service checks two things inside the transaction, as it checks the app limit today:
- the app's total;
- `store.person_size(app, space, 'each', email)`, minus the size of the record being replaced.

256 KiB holds a lot of answers and stops one viewer from using the app's 20 MiB on their own.

### 5. Owner removes one person's entries on the owner listener
- `service.remove_entries(app_id, email, target)` checks the caller is an owner and deletes every `each` row of `target` in `LIVE` and in the preview space.
- The owner listener gets a confirmation page and a POST under `/mini-apps/a/<id>/entries`, with the usual Fetch Metadata and CSRF checks. The page names the person and the count.
- The app's page lists people with `each` entries (email and count) beside the grants, each with **Remove entries**. Unsharing does not touch entries.
- No snapshot is taken: snapshots are for undoing migrations, and the confirmation covers a mistaken removal.
- No MCP tool is added.

Alternative: let the owner delete others' `each` records through the SDK. Rejected: the owner runs agent-written code, so a bad version would silently delete everyone's answers whenever the owner opened it. A page action is deliberate, and the code never gets that power.

### 6. Everything that walks all rows includes `each`
- `store.rows(people=...)` keeps `shared` and `each`, plus the listed people's `mine`. So:
  - previews copy every `each`, which the owner can read anyway;
  - export (`people={caller}`) gets every `each` too.
- `service.export` writes `{"shared": {...}, "each": {collection: [{id, by, value}]}, "mine": {...}}`.
- `people_with_data` counts distinct `person` over `mine` and `each`.
- Steps need no change. A test proves `rename_collection` and `rename_field` keep authors, and that a collision is checked per author.
- Snapshot and restore copy rows whole, so they already keep `each`.

### 7. The SDK, the shell, the skill
- `sdk.js`: only the header comment (`"shared" | "mine" | "each"`, `list` returning `by`).
- `shell.js`: unchanged. The README rule "A new SDK call is a new entry in CALLS…" does not apply, since no call is new, but the browser check runs again.
- The skill's data section gains `each`.
- `examples/rsvp.html` changes from a derived id in `shared` to `each.put("answers", "me", ...)`. Viewers can answer. It shows names the people typed and keeps `by` for the owner, and the agent tells the person emails are visible.
- The editor warning stays for `shared`.

## Risks / Trade-offs

- [Participants see each other's emails] → Stated on the sharing section, in the guide and by the agent through the skill. An app that wants it can show a typed name and not `by`, but anyone can read `by` through the SDK.
- [An approved stranger spams entries] → Per-person limit, and **Remove entries** on the page. Revoking the grant stops new ones.
- [Rolling back the image after `each` data exists] → The old `export` indexes `out[r.scope]` and fails on an `each` row, and old apps cannot read `each`. Mitigation: release notes say to remove `each` entries before a rollback. No migration of the table is needed either way.
- [`list` across many people hits `MAX_LIST`] → It caps at the same number as today. Apps with more answers than that are beyond Mini Apps' size anyway.
- [Apps keep using `shared` with editors out of habit] → The skill and example lead with `each` for one-answer-per-person apps. The save warnings from `mini-apps-agent-feedback` don't police this: it is a judgement, not an error.

## Migration Plan

Nothing to migrate: no existing row has `scope = 'each'`. Deploy with the image. Update the skill with `lolloctl skills all`. Rollback: see Risks. Archive after `mini-apps-agent-feedback` so the `agent-tools` delta applies on top of that one's.

## Decisions during implementation

- **`get`, `put` and a conflict's `current` carry `by` too, not only `list`.** Decision 2 puts `by` on every `each` record; an app can then handle one record shape whatever call it came from.
- **`list` on `each` shares its cap out between people** (`records_across(..., limit)`). Decision 1 orders by id then person and cuts at `MAX_LIST` (5,000), but 256 KiB holds far more tiny records than that, so one viewer could have pushed everyone else's answers off the list. Past the cap, each person's first records now go in before anyone's later ones; the order of the result is still by id then person. The cut is in SQL, so the service never loads more than the cap.
- **`lint.py` knows `each`.** The tasks did not name it, but the save warning for an unknown scope would otherwise have told agents that `each` does not exist.
- **Snapshots count people with only `each` data** (`add_snapshot`'s `people`), as `people_with_data` does, so the restore page's number is right.
- **The confirmation is a page of its own, `entries?person=<email>`, and refuses (404) a person with no entries**, so it never offers to remove nothing. The address is in the query string of a page only owners can open; the service logs paths without queries.
- **The confirmation says that older snapshots may still hold the entries.** Decision 5 takes no snapshot at the removal, but one kept by an earlier migration still has them, and restoring that version brings them back. Purging snapshots would break "a restore puts the data back as it was", so the page, the guide and the README say it instead.
- **The export button now says "Export data (JSON)"**, with what it holds in the text below: naming all three scopes in the button made the page wider than a phone's screen (seen in the browser check).
- **The requests page's description of a viewer** now names entries too, since approving a stranger as a viewer lets them add some.
- **The example counts only records with the id `me`** and shows `by` to the owner only. A person can store other ids from the developer tools, so counting every record would let one person answer many times; and the owner needs to know who is behind a typed name.
- **The flow diagram keeps its pinned source revision**: only a note and a card line changed, and neither cites a source.
- **After a code review:** a step stopped by an `each` record names its author to the owner, never to the agent; someone a migration took past the per-person limit can still shorten entries; migrations don't check that limit; the skill now says that text from data is untrusted and that no step moves records between scopes. `mine` stays without a per-person limit (a non-goal here), now written down as a known limit in the README and the guide.
- **At most 1,000 `each` records per person and app** (`MAX_EACH_RECORDS`), decided by the user after the code review; the spec says so. Decision 4 limits only the size of the values, and 256 KiB holds 262,144 one-byte records: opening a draft with them took 1.4 s, during which the service answers no one, and 239 MiB of the container's 384. Counting a fixed overhead per record instead was rejected as harder to explain.
