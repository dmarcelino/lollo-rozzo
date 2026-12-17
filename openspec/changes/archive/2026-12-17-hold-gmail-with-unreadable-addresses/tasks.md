# Tasks

Every email and address in a test is synthetic, with the repo's placeholders. For each task, write the tests first and see them fail.

## 1. Reply-to addresses

- [x] 1.1 Read every reply-to address and send the one furthest from the sender (design D2). Verify with tests in `test_screening.py`:
  - two addresses in one header, and two headers, in either order: the request carries the one at another domain;
  - several addresses at the sender's domain and subdomains, also under `co.uk`: none differs by registrable domain;
  - one ordinary address, with a display name, a comma in quotes or a comment: the request is the same as before;
  - an empty header: none;
  - a header of 4 times as many addresses takes about 4 times as long.
- [x] 1.2 Flag a reply-to that can't be read (design D1). Verify with tests that `"pay me"@evil.example`, alone or next to a readable address, gives `suspect` and `reply_to_differs@own`, that a stranger's run is held and a trusted sender's is not, and that `test_a_long_from_or_reply_to_never_skips_the_screen` still passes.

## 2. Senders that can't be read

- [x] 2.1 Flag an email without a readable sender (design D1). Verify with tests for an odd address, no sender, and two sender headers:
  - `clean` becomes `suspect` with `sender_unverified@own`; `high` stays `high`, keeps its codes and goes to Spam;
  - the label, the held list and the notice follow;
  - no answer from the screen stays unscreened, and `NOT_SCREENED` stays as it is;
  - with screening off nothing changes (`test_an_unreadable_sender_is_set_aside`).
- [x] 2.2 Let released mail without a readable sender run (design D3). Verify with tests that a release from the held list and one from Spam each start the run on an "anyone" rule, within the hourly limit and without using a new-sender place, that the next such email is held again, and that `test_released_mail_from_a_new_sender_over_the_cap_is_set_aside` still passes.

## 3. Docs

- [x] 3.1 Update `docs/gmail-triggers.md` (what is flagged, and what **Release** does) and the rules in `gmail-triggers/README.md` (the new-sender cap, and mail whose addresses can't be read). Verify that `node scripts/check-doc-links.mjs` passes, and that the Gmail diagrams still say what the code does.

## 4. The whole change

- [x] 4.1 Run `tests/run-sidecar.sh gmail-triggers` and `tests/run-sidecar.sh mail-screen`, and `openspec validate hold-gmail-with-unreadable-addresses --strict`. Verify that all pass, and that only the content tags (`release/content-tag`) of Gmail triggers and of the images built with `lollo-common` differ from the branch before this change, each computed from a clean export.

## Workflow follow-up

- Archive `screen-mail-for-injection` first, then `close-mail-screen-gaps`, then this change.
- Merge into `outlook-mcp-experimental`, and fix the unreadable reply-to in the Outlook sidecar there.
