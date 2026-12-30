# Tasks

Tests come before the code they check, and use a clock of their own, so that no test waits for the pace. This change comes after `teams-search-paging`, and was to be archived after `teams-self-messages`, whose capability it adds to. It was archived first, on 2026-12-30: `openspec/specs/outlook/teams-self-messages` starts with this change's requirement and that change's Purpose, and that change adds the rest.

## 1. The pace

- [x] 1.1 Test, then write, `teams_pace.py` (D1, D2, D3): both limits with many requests at once, waiting requests when a pause begins, every form of `Retry-After`, a second pause, and the log line.
- [x] 1.2 Use it in the client, the search and the writer (D6). Verify that after a 429 or 503 nothing is sent until the wait is over, for each of them, and that a paused search leaves reading alone.
- [x] 1.3 Give the tests and `tests/memory_downloads.py` a pace that doesn't wait, so that the memory check still measures the worst case.

## 2. The search

- [x] 2.1 Test, then write, fetching in groups (D4): how many messages a search for 10 fetches, no gap or repeat, and the same `more` with and without matches an agent can't have.
- [x] 2.2 Test, then write, keeping the matches (D5), for a pause and for a search that runs out of time while it waits for its turn.
- [x] 2.3 Say in the tools' descriptions how to ask for less.

## 3. Docs and checks

- [x] 3.1 Update `outlook/README.md`, `docs/outlook.md` and the Outlook line of the root AGENTS.md.
- [x] 3.2 Run the Outlook Python suite, `node scripts/check-doc-links.mjs` and `openspec validate teams-request-pacing --strict`. CI runs the container suites.

## 4. On a real account

- [x] 4.1 After a deploy, and with the person's OK: look at the log for pauses after a few ordinary searches. Record in design.md which service asked, if any, and after how many requests.
