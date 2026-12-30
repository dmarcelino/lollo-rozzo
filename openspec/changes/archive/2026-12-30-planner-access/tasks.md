# Tasks

Built after `teams-read-only` is merged. Groups 1 to 6 use a fake Graph. **Groups 5 and 6 wait for R5 and R6 (task 4.1)**, because changing and assigning tasks were not tested. Tests use `alfred@example.com`, `hal@example.com` and made-up ids, plans and tasks, never anything a real account returned.

## 1. Settings and the page

- [x] 1.1 Add the service `planner` with its five levels, the connected switch and its account, the listed plans (at most 50) and the assignee list to `levels.py`, read leniently and saved strictly (D2, D5). Verify with tests for a policy file from before this change, an unknown level, a level of another account, a malformed plan id or address, and an empty assignee list that allows nobody while mail's empty list still allows everyone.
- [x] 1.2 Give Planner its own section on the page with the texts of "The page says what agents read and who sees what they write" and "The page says what can't be undone", and leave it out of the policy form's loop. Verify with page tests that saving other levels leaves Planner as it was and that each form needs its token, and look at it at phone and desktop width with the keyboard only.

## 2. The shared Graph token

- [x] 2.1 Make the store of `teams_session.py` the Graph session of both, with `teams.enc` unchanged (D1). Verify with tests for each of the four combinations of Teams and Planner on and off, a token that opens only one of them, another account's file deleted on load, and a `teams.enc` from before this change.
- [x] 2.2 Let a sign-in and a renewal take the token when either service needs it, and allow `graph.microsoft.com` in the proxy while either is connected or connecting. Verify the scenarios of "Teams and Planner share one Graph token", "Planner and the other services fail apart" and "The sign-in browser reaches Graph for Planner", and that the Outlook and SharePoint sign-in tests pass unchanged.
- [x] 2.3 Connect Planner from the page, show its status and reason, and turn it off. Verify the scenarios of "Planner connects with the kept sign-in" and "Planner belongs to the connected account".

## 3. Reading

- [x] 3.1 Write `planner_client.py` (D6). Verify with an `httpx.MockTransport`: a redirect, a next page at another host or path, 401, 403, 429 with a wait, an answer over 4 MB, ids that are paths, and a test that fails if it can send anything but `GET`.
- [x] 3.2 Write the reader (D10). Verify with a table of cases: hidden text, a name that can't be found, and "own" for no assignee, only the person, the person and another, and only another.
- [x] 3.3 Add the reading tools with cursors of their own. Verify each scenario of `planner-reading`, that a full page stays below Lettuce's limit (`tests/test_answer_size.py`), and that nothing goes to the screen (D11).
- [x] 3.4 Fill the page's choice of plans, and accept a plan's link. Verify with a plan title that holds markup shown as text, and with a link to another host refused.

## 4. Testing the open questions

- [ ] 4.1 (R5 and R6 answered on 2026-12-29; the rest skipped by the person on 2026-12-30, see design.md.) Answer R3, R5 and R6 on a real account, in a plan its owner made for the test, with their agreement and their IT department's. Print only yes, no, counts, field names and status codes. Verify that design.md holds each answer, without a name, host, tenant, id or title. If R3 or R5 fails, stop and take it to the person.

## 5. Writing: the gate, create and edit

- [x] 5.1 Write `planner_writer.py` with its four writes (D6, D8). Verify that no other method or address can be sent, that no body can hold `planId`, that a write without an answer is sent once, and that one answered 401 is sent at most twice.
- [x] 5.2 Write `planner_rules.py` (D7). Verify with a table of every level against every write and every kind of task (unassigned, own, shared, a colleague's), each in a listed and an unlisted plan.
- [x] 5.3 Add the tool that creates a task. Verify each scenario of "Create adds a task for nobody or for the person", and a bucket of another plan refused.
- [x] 5.4 Add the tool that changes a task, for the person's own tasks. Verify each scenario of "Edit covers only the person's own tasks", and a 412 for the task and for its details.

## 6. Writing: manage and full

- [x] 6.1 Find an assignee by exact address and check them against the assignee list. Verify with an address not found, one found twice, one that is no bare address, a `@domain` entry, and mail's list having no effect.
- [x] 6.2 Add changing anyone's task, assigning and taking off at `manage`. Verify each scenario of "Manage covers anyone's task and assigns to listed people", and that taking off someone who isn't on the assignee list works.
- [x] 6.3 Add the tool that deletes a task, at `full` only (D3, D9). Verify each scenario of "Only full deletes" and "Deleting names one task by its id and its title", and that no order of calls below `full` sends a `DELETE`.

## 7. The whole

- [x] 7.1 Update `docs/outlook.md`, `outlook/README.md`, `outlook/DESIGN.md`, AGENTS.md's Outlook line, ARCHITECTURE.md, `docs/architecture.md` and the Outlook diagrams. Add the licence notice if code was ported from `owa-planner`. Verify with `node scripts/check-doc-links.mjs`, and that no doc still says the Graph token is kept only for Teams or is only read with.
- [x] 7.2 Check memory: ten large Planner answers while mail is read and a SharePoint file is downloaded, in a container limited to 256 MB. Verify that the mail is read and the container stays up.
- [x] 7.3 Run every check in the Build and test sections of `outlook/`, `outlook/signin/` and `tests/`, plus the link check and `openspec validate planner-access --strict`. Verify that all pass, and report any that fail or could not run.
- [ ] 7.4 (Skipped by the person on 2026-12-30, see design.md.) **Before any release:** repeat the main cases of each level with the built sidecar, on the account and plan of task 4.1, and answer R1, R2 and R4. For R1, a second person in the same tenant says what they were told when a task was assigned to them, changed and deleted. Verify that design.md holds each answer and that the page and the guide say what R1 found.

## Workflow follow-up

- Archive `outlook-rest-streamed-signin`, `sharepoint-read-only` and `teams-read-only` first. Then add this change's deltas for the requirements named in proposal.md, and archive this one.
- Say in the release notes that Planner is new, off by default, not screened, able to overwrite tasks from `edit` and delete them for good at `full`, and checked on the tenants it was checked on.
