# Design

## Context

See proposal.md for the motivation. What shapes the approach:

- `teams-read-only` takes a Microsoft Graph token from the requests Outlook's own page makes, seals it in `teams.enc`, and renews it at the call that needs it. It accepts a token only if it can read chats, and keeps one only while Teams is on.
- Microsoft documents `Group.ReadWrite.All` as enough to read, create, change and delete Planner tasks. `Tasks.ReadWrite` is the narrower permission, which this token doesn't have.
- Changing or deleting a task needs its last ETag in `If-Match`. A task's description and checklist are a separate object with an ETag of its own.
- Graph's Planner API doesn't reach premium plans.
- Microsoft's support page says that a deleted task can't be recovered.
- [`owa-planner`](https://github.com/damsleth/owa-tools) (MIT) uses the same API with the same kind of token. It reports live reads; its writes were seen only in its code and tests.
- The container has 256 MB, shared with mail. `letta mcp call` gives up after 60 s.

### What was tested

One real tenant, 2026-12-29, with throwaway scripts run in a running `lollo-outlook`, using the token it kept for Teams.

| # | Question | Answer |
|---|---|---|
| L1 | Does the kept token open Planner? | **Yes.** It holds `Group.ReadWrite.All` and no `Tasks.*`. `GET /me/planner/plans` answered 200 |
| L2 | Can it create a task? | **Yes.** `POST /planner/tasks` with a plan and a title answered 201, and the task could be read back |
| L3 | Does a create need `If-Match`? | **No**, though one line of Microsoft's overview says every `POST` does |
| L4 | Does it work in a plan whose container isn't shown as a group? | **Yes.** Graph gave the container's type as `unknownFutureValue`. What kind it is was not found out |
| L5 | Can it delete a task? | **Yes.** `DELETE` with the task's ETag answered 204, and reading it then answered 404 |

One run each. Changing a task, its details and its assignees was not tested.

### What is still open (task group 7)

| # | Question | If the answer is bad |
|---|---|---|
| R1 | Is someone told when a task is assigned to them, changed or deleted, and how? | The page and the guide say what happens. If a change tells the present assignees, take it to the person: mail checks everyone Outlook would write to, and `manage` checks only who is added |
| R2 | Does `/me/planner/plans` leave out plans the person can open? | The tool says that the list may be incomplete. A plan can still be read and listed by its id |
| R3 | Does Outlook's page send the token when Teams is off? | It should, since the page doesn't know of Teams' switch here. If not, stop |
| R4 | What does Graph answer for a premium plan? | The tool gives that answer's meaning, or says only that the plan can't be read |
| R5 | Do `PATCH` of a task, its details and its assignees work with this token, and does an old ETag answer 412? | Without them, `edit` and `manage` can't be built as designed: stop and take it to the person |
| R6 | Can an address be turned into one directory id, and ids into names? | Without the first, agents can assign only to the person. Without the second, assignees are shown as "someone else" |

R5 and R6 are answered before groups 5 and 6 are built, because those depend on them.

## Goals / Non-Goals

**Goals:**
- Each level adds a risk the person can see: other people's plans, then their own tasks, then other people's tasks, then tasks gone for good.
- One place decides whether a write may happen, and every write passes through it.
- Planner can break, expire or be refused without touching or slowing mail.

**Non-Goals:**
- A general Graph client.
- Any change to `lollo-common` or the mail screen.
- Undoing what an agent did.

## Decisions

### D1. One Graph token for Teams and Planner
The store of `teams_session.py` becomes the Graph session of both. It is kept while either is connected and deleted when neither is. `teams.enc` and its seal stay as they are, so a connected Teams stays connected.

A token is taken when its audience is Graph, its account and tenant are the mailbox's, and it holds a permission one of the connected services needs. Each service then checks its own: Teams for chats, Planner for `Group.ReadWrite.All` or `Tasks.ReadWrite`. So a token that opens only one of them leaves the other with a reason on the page.

Renewals keep Teams' rules: mail never waits for one, and after a failure none is tried for ten minutes.

*Alternatives:* a second file with the same token, which is one more copy of the same credential; needing Teams to be on, which would make the person open their chats to get their plans.

### D2. Five levels
`levels.py` gains the service `planner` with `readonly`, `create`, `edit`, `manage` and `full`.

```
             reads     creates    changes        assigns to   takes off    deletes
 readonly    any plan  -          -              -            -            -
 create      any plan  listed     -              self (new)   -            -
 edit        any plan  listed     own tasks      self (new)   -            -
 manage      any plan  listed     any task       the list     anyone       -
 full        any plan  listed     any task       the list     anyone       any task
```

Everything right of "reads" is in listed plans only.

**Own task:** the connected account is its only assignee, as the person decided. Two things follow, and the page says both:
- A task a colleague created and gave only to the person is their own, so `edit` can change it.
- An unassigned task is nobody's own. An agent at `create` or `edit` can't change the unassigned task it just made. That needs `manage`.

### D3. Only `full` deletes
Nothing below `full` deletes a task, not even the person's own. `manage` can take people off a task, because handing one from a colleague to another is ordinary work. If `edit` or `manage` could delete own tasks, an agent at `manage` could take the others off a shared task, which makes it the person's own, and then delete it. With one level that deletes, whose task it is doesn't matter for deleting.

What remains: from `edit` up an agent can overwrite a task's title, description and checklist, at `manage` also in other people's tasks, and nothing here brings the earlier text back. The page and the guide say so.

*For a later version:* the sidecar keeps the task as it was before each change, removal and delete, sealed and for a limited time, and the page shows it so that the person can put it back. It needs a store of its own and keeps colleagues' text, so it was left out of this one.

### D4. Reading covers every plan
`readonly` reads any plan the account can open, as the person decided: reading changes nothing, and an agent can find a plan before it is listed.

What it costs: anyone who can write in one of those plans can put text in front of the agent, and from `create` up the same agent can write. The limits on writes hold whatever that text says, and the text carries the untrusted-content note.

The list of plans is therefore about writing only. A write elsewhere is refused with an answer that names the list and the page. There is nothing to hide, since the agent can read the plan.

### D5. Two lists, both closed when empty
- **Plans agents may write in:** at most 50 ids, picked on the page from the person's plans or added by a plan's link.
- **People agents may assign to:** addresses or `@domain` entries, in the form mail's list has and through the same code (`recipients.py`).

An empty assignee list allows nobody but the person. **Mail's list works the other way:** empty means no restriction. The page says so next to the list, since the two look alike.

*Alternative:* one list for both, which the person decided against. Changing who may get mail would silently change who may get tasks.

### D6. Two classes that send
- `planner_client.py` sends `GET` only: plans, buckets, tasks, details, and the directory for assignees.
- `planner_writer.py` sends four things and no other: `POST /planner/tasks`, `PATCH /planner/tasks/{id}`, `PATCH /planner/tasks/{id}/details` and `DELETE /planner/tasks/{id}`.

Both build every address themselves from checked ids, go straight to `graph.microsoft.com` over HTTPS, use no proxy and follow no redirect. An answer is counted as it arrives, up to 4 MB. A next-page link is used only with the host and path of the request it continues.

The body of a write is built from named fields, never passed through from the agent. It never holds `planId`, so a task can't be moved to a plan outside the list.

### D7. One gate for writes
`planner_rules.py` decides, from a task read just before the write:

```
 level --> read the task --> plan listed? --> whose task? --> who is added or taken off?
                 |                                                      |
                 +--------- the ETag of that same read ------------> write
```

The task is read again right before the write, and left alone if it changed since the first read. The ETag of that read goes with the write: Microsoft refuses (409 or 412) a delete, or a change of a field that changed since. It accepts a change of another field, so someone who joins in the moment after the last read doesn't stop it. That is accepted. The tool says when the task changed, and doesn't try again by itself.

A description or checklist has its own ETag, which doesn't change with the assignees. The task is read right before those writes too, and the same moment is left.

A bucket must be one of the plan's own.

### D8. Writes are not repeated
A write that ends without an answer may have happened. The tool says that it doesn't know, and how to check. The one exception is a 401: Microsoft refused it before doing anything, so the token is renewed and the write sent once more. A token about to expire is renewed before the write.

A create with a description is two writes. If the second fails, the answer gives the new task's id and says that it has no description, so the agent doesn't create it again.

### D9. Deleting names the task twice
The delete tool takes one task's id and its title, and refuses when they don't match. A wrong id is an easy mistake for a model, and nothing brings the task back.

*Alternative:* the person approves each delete on the page. Safer, but no other Outlook tool works that way, and the person chose a level instead.

### D10. What a task gives
Title, plan, bucket, progress, priority, dates, assignees' names, and for a single task its description, checklist and links. Text goes through `lollo_common.mailtext`. Lists are cut to a page with a cursor, below the 30,000 characters Lettuce passes on.

An answer says whether the task is the person's own and whether its plan is listed, so that an agent knows what it may do without trying.

### D11. No screening, as a written exception
As for Teams (its D9): plans can hold hundreds of tasks and would use up the daily limit meant for mail. `outlook/README.md` gets a fourth exception. With the switch on, answers carry `screen: unscreened`.

### D12. No skill
The tools' descriptions say what is needed.

## Risks / Trade-offs

- [An agent deletes something that mattered] → Permanent, and nothing here can undo it. Only at `full`, in listed plans, one task a call, with its title. The page says so before the level is chosen.
- [An agent overwrites something that mattered] → Can't be undone here either. Own tasks at `edit`, anyone's from `manage`, listed plans only. A history is a later version's (D3).
- [Text in a plan steers an agent that can write] → Marked as untrusted, not checked. The lists and levels hold whatever the text says, but within them an agent can be misled.
- [The token can do far more than Planner: write files, change groups, send chat messages] → Four kinds of write, held by a test. The guide says that this limit is ours, not Microsoft's.
- [Colleagues don't know that an agent wrote it] → It shows under the person's name. Said on the page and in the guide.
- [Findings from one tenant don't hold elsewhere] → R1 to R6 are checked before release, and the docs say what was tried and where.
- [Microsoft's page stops sending the token] → Planner and Teams stop, each with a reason on the page. Mail goes on.

## Migration Plan

1. The upgrade changes nothing visible: Planner is off, and `teams.enc` is read as before.
2. Rollback: the earlier image ignores the new keys of `policy.json` and drops them on its next save, so Planner is off after upgrading again. An image that knows Teams deletes `teams.enc` at start when Teams is off; one from before Teams ignores the file, which stays sealed on the volume.

## What the person decided on 2026-12-29

- Reading covers every plan the account can open (D4).
- The assignee list is separate from mail's allowed recipients (D5).
- Five levels, the last one named `full`; "own" means only assignee; deleting is in the first version, at `full` only (D2, D3).
- `manage` can take people off a task (D3).
- A delete gives the task's title as well as its id (D9).
- A history of what agents changed waits for a later version (D3).

## Decisions during implementation

Made while building, without the person unless it says so.

**Groups 5 and 6 were built before task 4.1 was run.** They were to wait for R5 and R6. On 2026-12-29 the person decided that writing be built, `manage` and `full` without a test first, to be tried by hand with a development build (task 7.4). Until 4.1 is run, changing and assigning are tested against a fake Graph only.

**What task 4.1 found.** One run of a throwaway script on the same tenant, 2026-12-29, with one test task that was assigned to the account itself alone and deleted at the end.

| # | Question | Answer |
|---|---|---|
| R5 | Does changing a task work? | **Yes.** Title, priority, progress and dates answered 204 and were read back |
| R5 | Its details? | **Yes.** Description and two checklist entries answered 204, and the entries kept their order |
| R5 | Its assignees? | **Yes.** Adding and taking off the person answered 204 and were read back |
| R5 | Does an old ETag answer 412? | **Not as expected.** A change of the same field, of the details, and a delete answered 409. A change of **another** field was accepted with 204 and written |
| R6 | An address into one id, and an id into a name? | **Yes,** for the person's own address and id. Not tried for anyone else |
| R3 | Does the page send the token when Teams is off? | **Not tested.** It needs a build with this change |

**Skipped (2026-12-30).** The person chose to archive the change without the rest of the check on a real account (tasks 4.1 and 7.4). R1, R2, R3 and R4 are not answered: whether someone is told when a task is assigned to them, changed or deleted, whether the list of plans is complete, whether the page sends the token when Teams is off, and what a premium plan answers. Assigning to anyone but the account itself was not tried, nor any level with the built sidecar. No doc or release note may say that these were tested.

**D7 did not hold as written, and was changed.** When a colleague joins the person's own task between the check and the write, the newer change is to the assignees, so Microsoft sees no conflict with a new title and accepts the old ETag. The person decided on 2026-12-29 to accept the gap and make it smaller, and the spec was corrected to say so. The task is now read once more right before each write, after a renewal too, and nothing is sent when it changed since the first read. What is left is the time between that read and Microsoft's handling of the write. In it, an agent at `edit` can change the title, bucket, dates, priority or progress of a task that was the person's own a moment before.

- **`teams_session.py` is now `graph_session.py`** (D1), since it is no longer Teams' alone. The file on the volume keeps its name, `teams.enc`, its seal's label and its fields, so a connected Teams stays connected and a rollback still reads it.
- **A working token is never replaced by one that opens less.** Of several tokens, the one that opens most of what is on is taken, then the one that lasts longest. Otherwise a renewal for Planner could take Teams' chats away.
- **A token no connected service can use is deleted,** also while one of the two is on, so that no credential is kept for nothing.
- **Each service has its own renewal, refusal mark and ten minutes of rest,** so a token without Planner's permission doesn't stop Teams. In a sign-in the two share one step.
- **A call that is still running when its service is turned off starts no renewal.** This holds for Teams too, where it was missing.
- **Connecting sets no level.** The person sets it after reading the points the spec wants next to it. Turning Planner off drops the level and keeps both lists, as Teams keeps its private chats.
- **An id is exactly 28 letters, digits, `-` or `_`,** the form Microsoft documents for plans and tasks. A stricter form than "no slash" also catches a title given in place of an id.
- **A link is accepted from `planner.cloud.microsoft` and `tasks.office.com` only** and is never opened. The forms of a link come from Microsoft's own addresses, not from a test on an account: if one isn't recognized, the page says to copy the address again and nothing is added.
- **A plan added by its link must be one the account can read,** checked with one request, so the list holds no plan by mistake.
- **The choice of plans is a page of its own,** as Teams' review is, because it asks Microsoft. The settings page never waits for Graph. Listed plans that Microsoft's list leaves out are shown first, so that they can be taken off.
- **The levels are radio buttons with a sentence each,** not a menu like the other services', since the spec wants what each level risks to be seen while choosing.
- **A description is read as plain text unless it holds an HTML element or a comment;** then it is read as a page would show it, with its line breaks. "a < b", `<hal@example.com>` and a word to fill in such as `<title>` stay as they are: an agent that writes a description back must not lose them.
- **The form of the level and the assignees names the account it was shown for,** as the forms of the plans do, so that a page left open from one mailbox can't set another's.
- **A task read alone is cut to fit** in what Lettuce passes on: first the description, then the checklist and links, each with how many were left out.
- **Planner supports neither `$top` nor filters, so a cursor remembers Microsoft's page and the tasks of it that were given.** A plan that changes meanwhile can still show a task twice or miss one, as Microsoft's own pages can.
- **Teams' and Planner's tools share one limit of two calls at once.** With two each, the memory check's peak rose by about 28 MB, to 221 of the container's 256 MB (task 7.2).
- **No code was ported from `owa-planner`,** so there is no licence notice to add.

Writing (groups 5 and 6):

- **The writer uses the reading client's token and renewal** (`with_token`), so the two can't differ in when they renew or rest. It sends through a method of its own.
- **The gate runs again right before each request,** on the task as read once more, also before the one repeat after a 401: a renewal can take most of a minute, in which the person may change the level or a list.
- **Any answer not known to mean "refused" counts as not known:** no answer, a 5xx, a redirect, a 201 without an id. A call that runs out of time while a write is out says the same.
- **An argument the writing tools don't know is refused.** The SDK leaves such arguments out silently, and then an agent that gave another plan would think it had moved the task.
- **A day is written as 10:00 UTC,** so that it is the same day in most time zones. Only days are taken, no times.
- **Priority and progress are Planner's own words,** written as the numbers Planner itself sets (1, 3, 5, 9; 0, 50, 100).
- **The checklist is changed entry by entry,** by ids that reading a task now gives, so that one change doesn't overwrite the rest. New entries carry order hints built by Microsoft's formula, to keep their order.
- **A description longer than 12,000 characters is refused:** reading gives no more than that, so an agent could not see what it wrote.
- **Someone is taken off by address, or by the name the task shows** when only one assignee has it. Without the name, people who left the directory could not be taken off.
- **An address matches a person's mail address or sign-in name.** If those belong to two people, it is refused.
- **`change` with nothing to change is refused** and sends nothing.
