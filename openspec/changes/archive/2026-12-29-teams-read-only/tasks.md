# Tasks

**Group 1 comes first, and nothing else starts before it passes.** If P1, P2 or P3 fails, stop: record it in design.md and take it to the person.

**P5's read marks and status are the exception:** the person decided on 2026-12-28 to check them by hand on a test build (task 6.3), so they don't hold up groups 2 to 6. P6's fields and P7's later renewals are checked there too. If that check shows read marks or a changed status, the change stops there and isn't released.

Groups 2 to 6 are built against a fake Graph that answers as the probe saw, and can each be a pull request. They are built on the `sharepoint` branch, before `sharepoint-read-only` is merged, as the person decided. Tests use `alfred@example.com`, `hal@example.com`, made-up ids and made-up messages, never anything the probe returned.

## 1. The probe

- [ ] 1.1 Agree with the person on the account: a test tenant, or one whose owner and IT department have agreed, plus a second account in the same tenant, an outsider and a guest to test with. Verify that design.md records that both agreed, without a name, host or tenant.
- [x] 1.2 Write the probe as throwaway code in `.scratch/`, run on a `lollito` stack on a separate engine (`tests/local-stack.md`), with the person signing in (it ran on a stack the person already uses, at their request: design.md). It prints only yes, no, counts, times, field names and status codes. Verify with a run against a fake that holds canary names, ids, tokens and messages, none of which may be printed.
- [ ] 1.3 Answer P1 and P2, and P7's token life and later renewals of Outlook and SharePoint. Verify that design.md holds each answer with its numbers, five runs for P1.
- [ ] 1.4 Answer P3 and P6 with test chats: one-to-one, group, meeting, over 25 members, one with an outsider, one with a guest, one whose outsider was removed. Verify that design.md holds the answers and D6's exact fields.
- [x] 1.5 Answer P4, first from the permissions the kept Outlook token names, then with one search for an old message. If it fails, answer P8. Verify that design.md says which form of D8 is built, with its address or its numbers.
- [ ] 1.6 Update the specs and design.md where an answer changed them, and delete the probe's code and output. Verify with `openspec validate teams-read-only --strict` and a search of the staged diff for real names, hosts and ids.

## 2. Settings and the review

- [x] 2.1 Add the service `teams` with the level `readonly`, the connected switch, the private chats (at most 500) and the review's account to `levels.py`, read leniently and saved strictly (D4). Verify with tests for a policy file from before this change, unknown values loading as off, a level whose account is not the connected one, and a malformed chat id.
- [x] 2.2 Allow `graph.microsoft.com`, by exact name, in the sign-in proxy while Teams is connected or connecting. Verify in `tests/test_proxy.py` that it is refused while Teams is off, and that a name under it and Teams' own hosts are refused.
- [x] 2.3 Give Teams its own section on the page with the three states of D4 and the text of "The page says what agents will see", and leave it out of the policy form's loop. Verify with page tests that saving the other levels leaves Teams as it was and that each form needs its token, and look at it at phone and desktop width with the keyboard only.

## 3. Connecting

- [x] 3.1 Let a `Run` wait for more than one kind of token, with no change for mail and SharePoint (D2). Verify that `tests/test_signin.py` and `tests/test_sharepoint_signin.py` pass unchanged.
- [x] 3.2 Write `teams_session.py`: `teams.enc`, tied to `oid` and `tid`, scrubbed from the logs (D3). Verify with tests for the seal, a file of another account deleted on load, a restart, and canaries absent from the volume and the logs.
- [x] 3.3 Take the Graph token by its audience, account and permission (D1), in a sign-in, a mail renewal that sees it in time, and a Teams renewal. Verify with the fake DevTools peer: a token without `Chat.Read`, another account's, one for another audience, none at all, and a mail renewal that ends without waiting for it.
- [x] 3.4 Add the Teams renewal with its own mark and its turn (D2). Verify each scenario of "Teams is renewed at the call that needs it" and "Teams and the other services fail apart", with all three services in turn.
- [x] 3.5 Connect in the background from the page, show the status and the reason, and offer the streamed sign-in. End a renewal and delete the token when Teams is turned off or the person disconnects, and ask for the review again on another account. Verify the scenarios of "Teams belongs to the connected account" and "Turning off and disconnecting delete the token".
- [x] 3.6 Update `outlook/README.md` (where each credential goes, the browser's hosts, renewal, Files, the `/data` files), AGENTS.md's Outlook line and `docs/outlook.md`'s list of what the kept sign-in is used for. Verify that no doc still says it is only for Outlook and SharePoint, and with `node scripts/check-doc-links.mjs`.

## 4. Reading

- [x] 4.1 Write `teams_client.py` (D7). Verify with an `httpx.MockTransport`: a redirect, a next page at another host or path, 401, 403, 429 with a wait, an answer over 4 MB, a test that fails if any other method can be sent, and one that the directory is asked for nothing but the sign-in names of given ids.
- [x] 4.2 Write `teams_rules.py` (D5). Verify with tests for a private chat, an outsider, a guest, an outside account the chat doesn't mark (`#EXT#`, in any case), a sign-in name that is empty or can't be looked up and is asked for again later, sign-in names absent from answers, page and logs, a member without a tenant, a 26th member who is an outsider, members that can't be read, a channel under an old id, `48:` feeds, `;messageid=`, an encoded path, and that every refusal reads the same.
- [x] 4.3 Write `teams_messages.py` (D6). Verify with a table of cases for every row, hidden text, a name with invisible characters, a quote of someone who left, and a sender who joined after the members were read.
- [x] 4.4 List recent chats in the page's review with a mark for private and the reason for those left out. Verify with a topic that holds markup shown as text, and that marking one ends every Teams cursor.
- [x] 4.5 Add `teams_list_chats` and `teams_read_chat` with cursors of their own. Verify each scenario of their requirements, two messages with the same time at the end of a page, and `tests/test_paging.py` unchanged.
- [x] 4.6 Mark answers `unscreened` while screening is on, and send nothing to the screen (D9). Verify that the screen's fake got no request and that `test_no_tool_reads_third_party_text_itself` covers the new tools.
- [x] 4.7 Write the Teams part of `docs/outlook.md`: the review, what is left out and why, that nothing checks chats, that colleagues aren't told, and the points of "The guide says what Teams access is". Add the rules, and the written exception to screening, to `outlook/README.md`. Verify with `tests/run-sidecar.sh outlook` and the link check.

## 5. Searching

- [x] 5.1 Build the form of D8 that task 1.5 chose. For Microsoft's search, that is `teams_search.py` with its one fixed address and `NOTICE-msteams-mcp.txt`; otherwise, looking through recent messages. Verify that no other address can get a `POST`, or that none is sent at all.
- [x] 5.2 Add `teams_search_chats` through D5 and D6. Verify each scenario of "Agents can search chats": a match in a private chat, with an outsider, in a channel, in a forwarded message and in a deleted one, queries written to leave the filter, and that the answer is the same with and without a match an agent can't have.
- [x] 5.3 Say which period was covered and when the search stopped early. Verify both scenarios of "Search says how far it looked".
- [x] 5.4 Add searching to `docs/outlook.md`, with how far it reaches and, if P5 found so, that searches show in the person's history. Change `outlook/README.md`'s rule on where Outlook's token goes, if it goes to the search. Verify with the link check.

## 6. The whole

- [x] 6.1 Update `outlook/DESIGN.md`, ARCHITECTURE.md, `docs/architecture.md` and the Outlook diagrams. Verify with the link check, and that `tests/run.sh outlook` passes with no change to `compose/outlook.yml` or `check_outlook`.
- [x] 6.2 Check memory: ten Teams answers at the size limit while mail is read and a SharePoint file is downloaded, in a container limited to 256 MB. Verify that the mail is read and the container stays up.
- [ ] 6.3 **Before any release:** repeat the main cases on the real account of task 1.1 with the built sidecar: connect, list, read, search, a private chat, a chat with an outsider before and after the person allows it, and a renewal of each service. Check too what design.md lists as not probed: P6's fields, a search by person, and the list of chats with members and last message in one request. **This is also where P5 is answered:** the person checks by hand that a message an agent read is still unread for them, and that the second account sees no read mark and no change of status. If it does, stop and take it to the person. Record yes, no and numbers in design.md, never a name, id or text. Verify that each of those cases has an answer there.
- [x] 6.4 Run every check in the Build and test sections of `outlook/`, `outlook/signin/` and `tests/`, plus `shellcheck`, the link check and `openspec validate teams-read-only --strict`. Verify that all pass, and report any that fail or could not run.

## 7. The correction of 2026-12-29

Tasks 2.1, 2.3, 3.5, 4.2, 4.4 and 4.7 were built with a review step before agents could read, and with no way to allow a chat with people from outside. This group replaces those parts; design.md says why.

- [x] 7.1 Let "Connect Teams" set the level, remove the step that let agents in, and turn Teams off and empty both lists on another mailbox (D4). Verify each scenario of "Connecting Teams lets agents read inside chats" and "Teams belongs to the connected account", a stack connected without the level included.
- [x] 7.2 Add the list of allowed chats to `levels.py`, read leniently and saved strictly, and use it in `teams_rules.py` (D5). Verify with tests for an outsider, a guest, an account the chat doesn't mark, a member that can't be looked up, a chat with over 25 members, members that can't be read, a private chat that was allowed, someone from outside who joins a chat of colleagues, and a permission taken back during a call.
- [x] 7.3 Move what agents will see next to "Connect Teams", and give each chat with people from outside its own choice, with the warning, on the list of chats. Verify with page tests, and look at both pages at phone and desktop width.
- [x] 7.4 Update `docs/outlook.md`, `outlook/README.md`, `outlook/DESIGN.md`, AGENTS.md's Outlook line and the Outlook diagrams. Verify with a search for the old rule and the link check.
- [x] 7.5 Run the checks of task 6.4 again. Verify that all pass, and report any that fail or could not run.

## Workflow follow-up

- Archive `outlook-rest-streamed-signin`, `outlook-drafts-before-organize`, `screen-outlook-mail` and `sharepoint-read-only` first. Then add this change's deltas for the three requirements named in proposal.md, and archive this one.
- Say in the release notes that Teams is new, off by default, not screened, and checked on the tenants it was checked on.
