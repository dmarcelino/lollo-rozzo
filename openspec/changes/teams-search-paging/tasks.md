# Tasks

Tests come before the code they check. They use the fake Graph and search, with made-up names, ids and texts.

## 1. One id for a search

- [x] 1.1 Make the fake search of `tests/teams.py` keep results by `cvid` and refuse a later row of one it doesn't have, in place of its refusal of uneven rows. Verify that the tests of today's paging fail with it.
- [x] 1.2 Test, then make, one id for all pages and cursors of a search and another for the next search (D1), never in an answer or a log line.
- [x] 1.3 Test, then write, the recovery and its note (D2, D3): the requests it makes, no repeat, a second 400, a 400 on row 0, and a request to slow down in the middle of it.
- [x] 1.4 Add the row to the log line of a refusal. Verify that the line still holds nothing of the answer but its code.

## 2. Docs and checks

- [x] 2.1 Correct the wrong explanation in `outlook/README.md` and the comment on `ROWS`.
- [x] 2.2 Run the Outlook Python suite, `node scripts/check-doc-links.mjs` and `openspec validate teams-search-paging --strict`. CI runs the container suites.

## 3. On a real account

- [ ] 3.1 (Partly done, see design.md, "Results on a real account".) After a deploy, and with the person's OK: read a search to its third page, and use a cursor again after a longer wait. Record in design.md what was seen, without any word, name or id.
