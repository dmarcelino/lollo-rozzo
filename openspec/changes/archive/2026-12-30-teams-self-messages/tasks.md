# Tasks

Group 1 comes first: S1 and S2 can stop the change, and S3 goes back to the person. The other groups use a fake Graph. Tests use `alfred@example.com`, `hal@example.com`, an agent named `Lucius`, and made-up ids and texts, never anything a live test returned.

## 1. The live test

- [ ] 1.1 (Skipped by the person on 2026-12-30, see design.md.) Agree with the person which test account is used, and how many messages it gets. Verify that design.md says nothing that could identify the account.
- [x] 1.2 Write the probe in `.scratch/`: it sends only the test messages of S1 to S8 to the constant address, uses the token kept for Teams, changes no file or setting, and prints only status codes, yes, no, counts and field names. Verify by running it against a fake Graph first, and show the person what it will send before it runs on the account.
- [ ] 1.3 (Skipped by the person on 2026-12-30, see design.md.) Answer S1 to S8 with the person looking at Teams on a computer and on a phone. Verify that design.md holds each answer. Stop at a failed S1 or S2, and take a failed S3 to the person before going on.
- [ ] 1.4 (Skipped by the person on 2026-12-30, see design.md.) Bring D4, D5, D6 and the specs in line with the answers. Verify with `openspec validate teams-self-messages --strict`.

## 2. The level and the page

- [x] 2.1 Add `self-messages` to Teams' levels in `levels.py`, with connecting still setting `readonly` (D2). Verify the scenarios of "Teams has two levels" and "Connecting gives readonly", and with tests for a policy file from before this change and one that an earlier build left closed.
- [x] 2.2 Add the level's form to the Teams section, with the texts of "The page says what self-messages adds", and correct the sentences there that say agents can never write. Verify with page tests that an old page or one of another account saves nothing, that saving chats leaves the level, and look at it at phone and desktop width with the keyboard only.
- [x] 2.3 Show when the token can't send. Verify the scenario of "A sign-in that can't send says so", for a token with `Chat.Read` alone and one with `ChatMessage.Send`.

## 3. The message

- [x] 3.1 Write `teams_format.py` (D3, D4, D5) and pin `markdown-it-py`. Verify with a table of every style and of the scenarios for links, HTML, mentions, names, unseen characters and length; and with a test that parses the result of many generated texts and finds only D4's tags, no attribute but `href`, and each `href` equal to its text.
- [x] 3.2 Write `teams_writer.py` (D1, D6), with `with_token` in `teams_client.py`. Verify with an `httpx.MockTransport`: 201, 401 once and twice, 403, 429 with a wait, 5xx, no answer, a redirect, and each of these for the mark; and with tests that fail if it can send to another address or if the reading client can send anything but `GET`.

## 4. The tool

- [x] 4.1 Add `teams_message_user`, with a description that says it reaches only the user, that the name is shown as the agent's claim, which styles work, when to use it (an alert, or a draft to copy into another chat), and not to send again when told that a message was sent or that it isn't known. Verify every scenario of `teams-self-messages` through the real app, an unknown argument, a call that runs out of time before, between and after the two requests, and that `48:notes` still can't be read or found.
- [x] 4.2 Extend the log canaries to texts, names and message ids. Verify that no line holds one.

## 5. The whole

- [x] 5.1 Update the rules in `outlook/README.md` (Teams, the list of files, the tests) and AGENTS.md's Outlook line: two requests to one constant address, in a class of their own; never a recipient, a mention or a second address; never reading that chat. Verify that no developer doc still says that Teams is only read.
- [x] 5.2 Update `docs/outlook.md` (choosing the level, what a message looks like, drafts, what S3 and S7 found, the security model), `outlook/DESIGN.md`, ARCHITECTURE.md, `docs/architecture.md`, `docs/operations.md`, `README.md` and the Outlook diagrams. Verify with `node scripts/check-doc-links.mjs`.
- [x] 5.3 Run every check in the Build and test sections of `outlook/` and `tests/`, the link check and `openspec validate teams-self-messages --strict`. Verify that all pass, and report any that fail or could not run.
- [ ] 5.4 (Skipped by the person on 2026-12-30, see design.md.) **Before any release:** test S1 to S5 and S8 with the built sidecar on the account of task 1.1, sent by an agent through the tool, S3 on a computer and on a phone. S4, S5 and S8 are answered here for the first time (design.md). Verify that design.md holds the answers and that the page and the guide say what was found.

## Workflow follow-up

- `planner-access` also changes `outlook/teams-connection`, in other requirements. Whichever is archived second is checked against the spec as it is then.
- When archiving, change the Purpose of `outlook/teams-connection`, which says "for reading only".
- The release still waits for the check that reading leaves no trace (openspec change `teams-read-only`, task 6.3). It can be done in the same session as task 5.4.
- Say in the release notes that agents can write to the person in Teams, off until the person chooses the level, and that it rests on something Microsoft doesn't document.
