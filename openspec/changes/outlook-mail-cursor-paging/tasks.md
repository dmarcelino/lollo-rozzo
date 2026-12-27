# Tasks

## 1. The cursors

- [x] 1.1 Add `outlook/src/lollo_outlook/paging.py`: a store that keeps a page (link, tool, connection number, headers or not, the first call's read arguments, links already followed) under a `secrets.token_urlsafe(16)` id, for one hour and at most 200 of them, the oldest dropped first, with a clock a test can set. A lookup gives the page only for the same tool, connection and headers choice, and otherwise nothing, with no reason. Verify with a new `outlook/tests/test_paging.py`: found again twice, unknown, expired, the 201st, another tool, connection and headers choice, and an id that holds no word of the link.
- [x] 1.2 Give `Service` one store, and clear it in `connect` and `disconnect`. Verify in `test_paging.py` that both empty it, and that a token renewal keeps it.
- [x] 1.3 Add `paging.py` to `outlook/README.md`'s Files table, and to its Rules: an agent gets a random id, never Outlook's link; the link is kept in memory only and never logged; every page passes the same checks as a first call. Verify with `node scripts/check-doc-links.mjs`.

## 2. Fetching a page

- [x] 2.1 In `outlook/src/lollo_outlook/outlook_client.py`, add a method that fetches a page of messages by its link through `_send`, with the shared mailbox's anchor when there is one, and maps the headers as `list_messages` does. Verify with `outlook/tests/test_client.py`: the link is requested unchanged, the anchor for the own and a shared mailbox, headers mapped when asked for, and a link to another host refused with no request.
- [x] 2.2 Make the fake Outlook in `outlook/tests/conftest.py` serve what its next link names: the link carries the first request's parameters and a `$skip`, for lists and searches, and following it gives the rows after it and a further link while rows remain. Verify that a client test goes through 250 messages in pages of 100, 100 and 50, and that the whole Outlook suite still passes.

## 3. The tools

- [x] 3.1 In `outlook/src/lollo_outlook/mcp_tools.py`, add `cursor` to `list_messages` and `search_messages`, in the order of checks design.md gives:
  - return `more` from both, and `cursor` only when `more` is true;
  - count a next link already followed as no further page;
  - make `search_messages`' `query` optional, and refuse a call with neither query nor cursor;
  - leave `limit` out of the schema's defaults and read it as 20;
  - compare repeated arguments after reading them, and refuse a different one by name.

  Verify with tool-level tests for every scenario of the spec's first four requirements, for both tools where both apply. Put them in `outlook/tests/test_mail_paging.py`. Each refusal test asserts that no request reached the fake Outlook.
- [x] 3.2 Refuse a cursor that no longer holds, with one answer for every case. Verify with a test for each: made up, the other tool's, expired, after a disconnect, after a sign-in as another account, after screening was switched on and off.
- [x] 3.3 Check each page as a first call. Verify with tests: mail set to off, and a shared mailbox taken off the list, between two pages; and in `outlook/tests/test_gate.py`, a stranger's flagged email on the second page of a list and of a search is withheld.
- [x] 3.4 Verify with a test that an answer and the logs hold no part of a link: search for a known word with more results, and look for the word, the mailbox, `skip` and `https` in the `cursor`, and for the link in the log records and in the files under the data directory.
- [x] 3.5 Rewrite the two descriptions: follow `cursor` while `more` is true; give it alone or with the same arguments; start again when it is refused; mail that arrives or moves between pages can come twice or be missed; `since` and `before` are for jumping to a period; a search ends where Outlook stops giving results, so narrow it to find more. Take out `list_messages`' advice on the last second. Replace `test_a_page_that_ends_inside_a_second_loses_nothing_done_as_described` in `test_mail_listing.py` with one that follows the cursor through 150 messages of one second. Verify that both pass.
- [x] 3.6 Update the docs: the two tools in `outlook/DESIGN.md`'s mail list, and in `docs/outlook.md` the "Listing mail" paragraph (page by page, searches too) and the screening note on the daily limit (reading a long search to its end counts as well). Verify with `node scripts/check-doc-links.mjs`.

## 4. Checks

- [x] 4.1 Run every command of `outlook/README.md`'s "Build and test", `tests/run-sidecar.sh outlook` on a Docker engine that runs no real stack, then `node scripts/check-doc-links.mjs` and `openspec validate outlook-mail-cursor-paging --strict`. Confirm all pass.
- [ ] 4.2 After section 5, with the change in a dev build that the operator installed, go through a real mailbox with both tools, three pages of 30 each, through `mcp_call`, with a check that prints only counts, received times, lengths and whether ids repeat. Confirm that Outlook gives a next link for a list, a list with a range and a search, that the pages follow on in order, and that no answer is cut. Screening may be on or off: whether later pages still hold the transport headers is checked in `screen-outlook-mail`'s task 8.1. Record in design.md what a search gives at most, the length of the longest page and the length of an id. If Outlook refuses or loops, or a page of 30 is cut, record it there and stop for a decision.

## 5. Pages that fit in one answer

- [x] 5.1 In `outlook/src/lollo_outlook/config.py`, replace `MAX_PAGE` with a cap per kind of item: 30 messages, 30 events, 50 tasks, with a comment that gives Lettuce's 30,000 characters as the reason. Use them in the four tools and their descriptions, and leave the default limits as they are. `calendar_view_all`, which free time uses, keeps asking for 100. Verify by updating `test_lists_are_capped_at_100` (`test_enforcement.py`), `test_a_limit_above_the_cap_gets_the_newest_100` and the 150 messages of one second (`test_mail_listing.py`), and the pages of 100, 100 and 50 and the limits of 100 in `test_mail_paging.py` and `test_readable_text.py`.
- [x] 5.2 In `outlook/src/lollo_outlook/mcp_tools.py`, show at most 3 recipients or attendees in the summaries of `list_messages`, `search_messages` and `list_events`, with `moreRecipients` or `moreAttendees` when some are left out. `read_message` and `read_event` keep them all, `cc` included, and so does every check of recipients before a change or a send. Say in the three descriptions what the count means and which tool gives everyone; in `list_events`', also to shorten the window when a list is as long as its limit. Verify with a test for each scenario of "A list shows at most three recipients of an item", for a search too, and that a change to an event whose fourth attendee is not on the allowed-recipients list is still refused.
- [x] 5.3 Add a test that measures the text of the answer as `/mcp` returns it (`content[].text`, not `structuredContent`) for both scenarios of "A full page reaches the agent whole", with ids of 152 characters. Verify that it fails with 50 messages or without the limit on recipients.
- [x] 5.4 Update the docs:
  - `outlook/DESIGN.md`'s tool list (the caps, the recipients shown);
  - `docs/outlook.md`: "Listing mail" (up to 30 at a time) and the screening note (a list of up to 30);
  - Lettuce's 30,000 characters in `outlook/README.md`'s Upstream seams and in the Outlook row of CONTRIBUTING.md's.

  Verify with `node scripts/check-doc-links.mjs` and that no "up to 100" for a list is left in them.
- [x] 5.5 Run the checks of 4.1 again and confirm all pass.
