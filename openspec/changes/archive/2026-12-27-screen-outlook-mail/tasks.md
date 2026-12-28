# Tasks

Every email, address and header in a test is synthetic, with the repo's placeholders. Run the Docker suites on an engine that runs no real stack.

## 1. Only visible text reaches agents

- [x] 1.1 Add failing tests in `outlook/tests/` for the scenarios of `outlook/readable-text`: each hidden text, invisible characters in a subject, a body with nothing to see, a preview after a hidden first line, a forward, a long text, an event and a task. Verify that they fail on the current code.
- [x] 1.2 Build a `ScreenRequest` from a Graph message, event or task in a new `screening.py` (design D1, D8), bodies clipped and `fitted()`. Verify with pytest: an HTML and a plain body, a body over `MAX_TEXT` marked `cut`, an address that can't be read sent as none, and a message that can't make a request reported as such.
- [x] 1.3 Replace `_to_text` and `bodyPreview` in `mcp_tools.py` with the visible text of that request, with `quoted`, `forwarded` and the shortened mark as fields, in the messages, events and tasks tools. Remove `MAX_BODY_CHARS`. Verify that 1.1's tests pass and that a list of 50 messages with 64 Ki characters of HTML each is answered without blocking other requests.
- [x] 1.4 Update `docs/outlook.md` (what agents get, and that a long text loses its middle), `outlook/README.md` (Files, a rule that text reaches agents only through `screening.py`) and the tool descriptions. Verify that `node scripts/check-doc-links.mjs` and `tests/run-sidecar.sh outlook` pass.

## 2. What Graph and Exchange answer, as documented

No mailbox to test with was at hand; the person decided on 2026-12-16 to use a mock. The check on a real one is task 8.1.

- [x] 2.1 Read Microsoft's documentation on the sender check's headers, `internetMessageHeaders`, the body, moved messages, `isOrganizer` and the flagged-email list, and record in `design.md` (D4, D5) what it says, what it leaves open and how each wrong guess would fail. Verify that every rule of D5 names its source or says that there is none.
- [x] 2.2 Give the fake Graph in `outlook/tests/` those headers and shapes: outside mail that passed and failed, a forged result, a forged internal mark, another organization's internal mark, inside mail, a draft, a sent copy, a moved message under a new id, and the flagged-email list with the documented `wellknownListName`. Correct the spelling in `outlook_client.py`, which never found the default list by name. Verify with a test that the default list is found when it is not the first.

## 3. A second caller of the mail screen

- [x] 3.1 Move `ScreenClient` to `lollo_common/screenclient.py` with its tests' behaviour unchanged (D10), and import it in `gmail-triggers/`. Verify that `tests/run-sidecar.sh gmail-triggers` passes with only imports changed in its tests.
- [x] 3.2 Add the read decision beside `decide` in `lollo_common/mailscreen.py` (D3). Verify with a test for every cell of D3's table, and that a trusted sender's mail is never withheld.
- [x] 3.3 Add `OUTLOOK lollo-outlook` to `SCREEN_SOURCES`, the profile and token to `compose/mail-screen.yml`, and `SCREEN_TOKEN` and `SCREEN_URL` to `compose/outlook.yml` (D11). Give `test_check_refuses_mail_screen_equal_caller_tokens` the real second caller. Verify with `tests/run.sh screen` and `tests/run.sh outlook`:
  - the screen is rendered with either profile and with neither it is not;
  - `up` makes each token once, and an older stack gets Outlook's;
  - `check` refuses Outlook's token in any other service.
- [x] 3.4 Read `SCREEN_TOKEN` and `SCREEN_URL` in Outlook's `config.py`, as Gmail triggers does: missing or malformed means screening is unavailable, not that the service fails to start. Verify with pytest.
- [x] 3.5 Update `lollo-common/README.md`, `mail-screen/README.md`, `compose/README.md`, `lib/README.md`, ARCHITECTURE.md, `docs/architecture.md`, the callers in AGENTS.md's Mail screen line, and the `lollo-rozzo-overview`, `mail-screen-flow` and `outlook-architecture` diagrams. Verify that `node scripts/check-doc-links.mjs` passes and that the ten suites of `lollo-common/README.md` pass.

## 4. Single messages

- [x] 4.1 Add the store `screening.db` (D7): the switch, the trusted list, verdicts, withheld items and releases, with their limits and the tie to the account. Verify with pytest: each limit, a restart, another account connected, and that no file under `/data` holds a known message text.
- [x] 4.2 Implement the sender check and who is trusted (D5), as D5 says. Verify with the fake Graph's headers for each case of 2.2, a domain entry, and a stranger's message in Sent Items.
- [x] 4.3 Implement the gate (D2, D3, D4) and use it in `read_message`. Verify the scenarios of `outlook/mail-screening` for single reads against a fake screen: clean, flagged stranger, flagged trusted, forwarded by the person, unscreened, model down with hidden text, screen back up, released, and a different message from a released sender. A withheld answer must hold no word of the subject or text.
- [x] 4.4 Put `list_attachments`, `download_attachment`, `create_reply_draft` and `create_forward_draft` behind the gate. Verify that each is refused for a withheld message, also after a move, that Graph gets no draft request, and that each works once it is released.
- [x] 4.5 Add a test that no tool in `mcp_tools.py` reads `subject`, `bodyPreview`, `body`, `title` or an attachment's name from a Graph answer itself (D2), and one that no MCP tool changes or shows the switch, the trusted list or a release. Verify that the first fails when a tool is changed to do so (then undo that).
- [x] 4.6 Check the logs. Verify that after a screening, a withheld read and a failed screening no log line holds a known sender, subject or text.

## 5. Lists and searches

- [x] 5.1 Put `list_messages` and `search_messages` behind the gate, with 4 requests at once, the 60 s limit, `pending` rows, screenings that go on after the answer, and one screening for the same content (D6). Verify with a fake clock and a slow fake screen: 50 new messages, the same list again without a new call, a search that meets a withheld message, and a shutdown while screenings run.

## 6. The page

- [x] 6.1 Add the screening section (D12): the switch with its refusals and the note about the operator's model, the trusted list, the withheld items with their release buttons, and the unscreened count. Verify with pytest: each refusal's wording, a domain entry, a subject holding markup and the `email_off` comment shown as text, a post without CSRF or from another origin refused, and the access policy saved without touching screening.
- [x] 6.2 Look at the page in a browser at phone and desktop width, with no items and with long subjects. Verify that everything can be reached and read, by keyboard too.
- [x] 6.3 Document it in `docs/outlook.md` (using it, running it, the security model with the measured shares and what is not covered), `outlook/README.md` and `outlook/DESIGN.md`, AGENTS.md's Outlook line and the `outlook-flow` diagram. Verify that every sentence about protection says detection, and that `node scripts/check-doc-links.mjs` passes.
- [x] 6.4 Extend the `handling-flagged-mail` skill to Outlook: what withheld, `pending` and `unscreened` mean, to tell the person and not press for a release, and not to look for another way to the text. Verify with the checks in `agent-skills/README.md`.

## 7. Calendar and tasks

- [x] 7.1 Put `list_events`, `read_event` and `find_free_time` behind the gate (D8). Verify the scenarios of "Invitations are screened like mail", that a clean invitation carries no `sender_unverified`, and that instructions in a location are screened.
- [x] 7.2 Leave title and text out of the flagged-email list's tasks while screening is on (D9), by list id too. Verify that a withheld email's subject does not come out through `list_tasks` or `read_task`, and that other tasks are unchanged and cause no screening.
- [x] 7.3 Add invitations to the withheld list on the page, and both cases to `docs/outlook.md`. Verify a release of an invitation with pytest.

## 8. The whole stack

- [ ] 8.1 (Skipped by the person on 2026-12-27, see design.md.) On a real mailbox, with its owner, check what 2.1 left open, with a read-only probe kept outside the repo that prints header names, result words and yes/no answers, never an address, a subject or text: the sender check for outside, forged and inside mail and in a shared mailbox, that drafts and sent copies have no delivery headers, that a list returns the headers, and so do the later pages of a list and of a search, which are fetched by Outlook's own link (`outlook-mail-cursor-paging`; without them nearly every message there gets `sender_unverified`), the same key in a list, in two reads and after a move, `isOrganizer` (that an invitation from outside can't set it), what Graph gives for a sender or reply-to address it can't read, and `flaggedEmails`. Verify each point, record the answers in `design.md` in general terms, and take the note out of the guide. If the sender check or the key does not hold, stop and take it to the person.
- [ ] 8.2 (Skipped by the person on 2026-12-27, see design.md.) On a test stack (`tests/local-stack.md`) with a model, try synthetic emails of each kind through an agent. Then, with the owner's agreement and a model fit for that mail, count on a real mailbox how much of a week's mail is withheld, `pending` and `unscreened`. Verify that no injected text reaches the agent from a withheld email, and record numbers only in `design.md`.
- [x] 8.3 Run the ten suites of `lollo-common/README.md`, `tests/run.sh`, `shellcheck`, the doc link check and `openspec validate screen-outlook-mail --strict`. Verify that all pass, and report any that fail or could not run.

## Workflow follow-up

- Archive `screen-mail-for-injection`, then `close-mail-screen-gaps`, before this change: its `mail-screen/verdicts` delta modifies requirements the first one adds.
- Then archive this change and check that `openspec/specs/outlook/readable-text`, `outlook/mail-screening` and `mail-screen/verdicts` hold the new requirements.
