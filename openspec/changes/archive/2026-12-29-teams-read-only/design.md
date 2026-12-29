# Design

## Context

See proposal.md for the motivation. What shapes the approach:

- `lollo-outlook` opens Outlook on the web in the sign-in browser, takes the bearer token of its first API request, and closes the browser. The kept Microsoft cookies open it again without the person. `sharepoint-read-only` already keeps expiry, renewals and log scrubbing per service.
- Two open-source projects (both MIT), read at the commits below and not run, report the following:

| Finding | Source | Date and basis |
|---|---|---|
| Opening `outlook.office.com/mail/` makes three Graph calls with a token that holds `Chat.Read` and `Chat.ReadWrite` | [`teams-access`](https://github.com/weirdapps/teams-access) `dc9a6e3`, `src/auth/browser-capture.ts` | August 2026, one tenant |
| Outlook's web client gets `Chat.Read` on Graph, and `GET /chats/{id}/messages` answers 200. Teams' own web client does not get it | [`msteams-mcp`](https://github.com/m0nkmaster/msteams-mcp) `3f7a280`, `docs/spikes/graph-api-scopes.md` | February 2026, live test |
| Outlook's REST token holds `SubstrateSearch-Internal.ReadWrite` | same spike | February 2026 |
| Microsoft's search finds Teams messages: `POST https://substrate.office.com/searchservice/api/v2/query` | `msteams-mcp`, `src/api/substrate-api.ts` | In use there, with a token of Teams' web client. With one redeemed from Outlook's sign-in it answered 400, unexplained |
| Graph calls from the page were missing for days at a time | `teams-access`, `src/commands/auth-renew.ts` | One tenant |

- Microsoft documents `Chat.Read` as enough to list chats and read their messages, at most 50 at a time, with `$expand=members` giving at most 25 members.
- The container has 256 MB, shared with mail. `letta mcp call` gives up after 60 s.

### What the probe must settle (task group 1)

| # | Question | Pass | If not |
|---|---|---|---|
| P1 | Does Outlook's page, opened from an empty profile with the kept cookies, send a Graph token that can read chats? | Within 35 s, five times in a row | **Stop** |
| P2 | Does that token list chats and read messages from `httpx`? | 200 for both | **Stop** |
| P3 | Do the members of a chat show their tenant, and guests as guests? Is the limit of 25 per chat or per answer? | Every outsider and guest can be told apart | **Stop**: people from outside could not be left out |
| P4 | Does a token Outlook's page already sends open Microsoft's search for Teams messages, and at which address? | A message over 6 months old is found, with a chat id that Graph takes | Use D8's second form |
| P5 | Does reading change read marks or the person's status, seen from a second account? Do searches show in the person's search history? | No | Read marks or status: **stop**. Search history: say so on the page |
| P6 | What do quotes, forwarded messages, app posts, edits and deletions look like, and whose name does `from` give? | D6's table can be filled in | Leave out what can't be told |
| P7 | How long does the Graph token last? Do Outlook and SharePoint still renew afterwards? | Over 30 minutes; yes | Take it to the person |
| P8 | Only if P4 fails: how many chats can be looked through in 45 s, and when does Graph answer 429? | Numbers for D8 | |

**Stop** means: record it here, build nothing, and take it to the person. The known way on is to open Teams itself and use its private chat service. It needs no approval either, but opens a much heavier page, may be visible to others, and has open questions of its own. It would be a new design, not a fallback in this one.

## Goals / Non-Goals

**Goals:**
- Teams can break, expire or be refused without touching or slowing mail.
- One place decides whether a chat, and a message in it, may be given. Every tool passes through it.
- The reading client can do nothing but `GET` four kinds of things: chats, members, messages and members' sign-in names.

**Non-Goals:**
- Two ways to reach chats. If Graph stops, Teams stops.
- A general Graph client. Mail and calendar stay on Outlook REST v2.0.
- Any change to `lollo-common` or the mail screen.

## Decisions

### D1. The Graph token Outlook's page sends
The token is taken from a request to `https://graph.microsoft.com/` whose claims name Graph as the audience, the connected account's `oid` and `tid`, and `Chat.Read` or `Chat.ReadWrite`. Any other token is ignored. Nothing is asked for: no refresh token is read or redeemed, and no page storage is read.

*Alternatives:* opening Teams (see above); redeeming the refresh token, which `outlook-rest-streamed-signin` removed as fragile and which is a stronger credential to keep; an app registration, which this is for people without.

The cost is that this token can do more than Teams' own: the spike lists writing files too. The kept cookies can already get such a token, so it adds little to what a thief of the volume and `stack.env` would have, and the guide says so.

### D2. Mail never waits for it
Outlook's token and Graph's come from the same page, but not at the same time.

```
 mail call, token expired       Teams call, token expired
   |                              |
   v                              v
 open Outlook                   open Outlook
   |                              |
   +- Outlook token: store,       +- Outlook token: store it too
   |  close, answer               |
   +- Graph token seen before     +- Graph token: store, close, answer
      that: store it too          +- none in time: Teams has a reason, mail is fine
```

- A mail renewal ends at Outlook's token, as today.
- A Teams renewal is a service of its own in `Signin` (`TEAMS`, beside `OUTLOOK` and `SHAREPOINT`), with its own mark for "Microsoft asked for the person", the same 35 s and 50 s limits, and the same turn-taking.
- In a sign-in, once Outlook is stored, the open page is given up to 15 s to send Graph's token before SharePoint's step. P1's times may change that number.
- `Run` looks for one token today. It gets one future per kind of token, so that the first Outlook token no longer ends what a Teams run waits for.

A tool answers within 55 s, as SharePoint's do, so a call that starts a renewal may end in "try again in a minute" while the renewal goes on.

### D3. `teams.enc`
A store like `sharepoint_session.py`: the token, its expiry, `oid` and `tid`, sealed in `/data/teams.enc` under a label of its own. A file of another account is deleted on load. A 401 means expired: renew once, repeat once. A 403 means no access and never renews.

### D4. Connecting is the one step
`levels.py` gains the service `teams` with the level `readonly`. `Policy` gains four things: whether Teams is connected, the account it was connected for (`oid`, `tid`), the ids of private chats, and the ids of chats with people from outside that the person allows (at most 500 each).

```
  off --"Connect Teams"--> readonly
   ^                          |
   +-- "Turn off", or --------+
       another mailbox
```

- "Connect Teams" sets the level. What agents will see is said next to that button, since nothing comes after it.
- The level counts only for the account Teams was connected for. Another mailbox turns Teams off and empties both lists, as it does for Planner.
- `teams` is left out of the policy form's loop and has its own form and routes, as SharePoint does.
- The page lists recent chats. Each can be kept private. One with people from outside, or whose members could not be checked, can also be allowed, with a warning beside the choice. Private wins over allowed, and drops it.
- Every change of the two lists works at once, and clears every Teams cursor.
- **A stack where Teams is connected without the level stays closed.** An earlier build had a separate step to let agents in, and its page promised that connecting let nobody read. The page says to turn Teams off and connect it again.

*Alternative:* a step in which the person looks through their chats before agents may read. Built first, and removed: the person had not asked for it (see "Decisions during implementation").

*Alternative:* the person picks each chat agents may read. Safer, but new chats would stay invisible until someone adds them.

### D5. One gate for chats
`teams_rules.py` answers one question: may an agent have this chat, and who is in it?

1. The id has the form of a chat's (`19:…@unq.gbl.spaces` or `19:…@thread.v2`, or the older `@thread.skype`) and is one path segment. Everything else is refused before a request.
2. It is not on the private list.
3. Graph gives it as `oneOnOne`, `group` or `meeting`.
4. Every member is a user of the person's `tid` and has no guest role. A missing or unknown field counts as outside.
5. The directory gives every member a sign-in name, and none holds `#EXT#`, in any case. No answer, or an empty one, counts as outside.

**A chat that fails only 4 or 5 is given when the person allowed that chat (D4).** Then every member is read, also past the 25 a list gives: otherwise the messages of those not read would be left out. If its members can't be read at all, it stays out. The permission is for the chat, not for the people in it: asking again for each person who joins would make long meeting chats useless. A chat of colleagues that someone from outside joins closes by itself, as nobody allowed it.

Step 5 is there because the probe found two outside accounts that pass step 4. In the chats it saw, another member kept those chats out anyway; a chat with only such a person and colleagues would have passed. Only people who pass step 4 are looked up, for chats that aren't private. A sign-in name is kept in memory for a day at most, as accounts seldom change their kind; a failed lookup isn't kept. Another connection, or turning Teams off, empties it. If the directory refuses every lookup, all chats but the allowed ones are left out, and the list on the page says that members could not be checked.

When a chat may have more members than the list gave, all pages of `/chats/{id}/members` are read first. Members are kept in memory for 5 minutes. That is safe because of the second check: **a message is given only if its sender is among those members.** Someone who joined a minute ago isn't, so their text is left out until the members are read again, and then the chat itself is.

Every refusal is the same `Refused` with the same words.

*Alternative to step 5:* accepting only addresses of the mailbox's own domain. It needs no other request, but drops every chat with a colleague on another of the organization's domains, and whether a guest can show an address on the own domain was not checked.

*Accepted cost of step 5:* people of a sister company whose outside accounts were added to the organization count as outside, also when the person sees them as colleagues. The person can allow those chats one by one.

*Alternative:* trusting the type of user on each message. The docs we read name a type but no tenant for a sender, so a former guest could pass as a colleague.

*Accepted cost:* messages of colleagues who left the chat are left out too.

### D6. What a message gives
A pure function in `teams_messages.py` turns Graph's message into what an agent gets, with the members from D5.

| In the message | Given |
|---|---|
| Text of a present member | Its visible text, through `lollo_common.mailtext`, as SharePoint's pages use it |
| Sender | The member's name from D5, never a name from the message |
| Quote of a present member | Who, and the quoted text |
| Quote of anyone else, forwarded message, card, picture, app's post | That one was there |
| File | Its name on one line, and its link |
| `deletedDateTime`, `lastEditedDateTime` | A mark; no text for a deleted one |
| System events | Left out |

Forwarded messages are left out because they can come from a private chat or one with outsiders. P6 fills in the exact fields.

A file's link opens with the SharePoint tools if its site is listed there. Nothing new is needed for that.

A message is shortened past 12,000 characters. An answer holds at most 50 messages and about 32,000 characters. Its cursor keeps the time of the last message given and the ids given at that same time, so that nothing is lost or repeated.

### D7. The client
`teams_client.py` has one method that sends, it sends `GET`, and it builds each address itself: `/me/chats`, `/chats/{id}` with `/members` or `/messages`, or `/users` for the sign-in names of given ids and nothing else (`$select=id,userPrincipalName`). It uses `trust_env=False` and `follow_redirects=False`, and counts an answer as it arrives, up to 4 MB. A next-page link is used only if it has the same host and path as the request it continues, and stays in `paging.py`. Teams has a `PageStore` of its own.

At most 4 requests run at once. A 429 or 503 ends the call with the wait Microsoft gave.

### D8. Search: one tool, one of two forms
P4 decides which is built. The other is not.

**If Microsoft's search opens:** `teams_search.py` holds the one `POST`, to one constant address, with a body that is fixed except for the words, the dates and the page. It is a class of its own, so the reading client stays `GET` only.

```
 words --> checked as sharepoint_search does (quotes, parentheses)
       --> ( words ) AND thread type chat or meeting
       --> hits: only chat id and message id are used
       --> D5 for each chat --refused--> dropped
       --> the message itself from Graph (GET) --> D6
```

Nothing of the hit's own text is given: it may be an excerpt of something D6 leaves out. A message that D6 gives no text for is dropped. The search asks for more rows when hits were dropped, up to a fixed number, and gives no total. The query format is ported from `msteams-mcp` with its notice.

This search sends the token whose audience it takes to that one address. If that is Outlook's token, `outlook/README.md`'s rule on where it goes changes, in the same commit.

**If it doesn't:** the sidecar looks through messages itself. It takes the allowed chats with activity in the period, newest first, and compares the words with D6's text, ignoring case and accents. By default it covers 7 days, at most 30 across chats, and further back in a single chat. It stops at 45 s or a number of requests P8 gives, and says how many days it covered. Nothing is kept or indexed.

*Alternative:* Graph's own search. `msteams-mcp` got a 403: it also needs a permission to read channel messages, which this token lacks.

### D9. No screening, as a written exception
The person decided against screening chats: an attack through a colleague's chat is unlikely, while chats would use up the daily limit meant for mail. Chats with people from outside are the dangerous ones, so each needs the person's permission, and the page warns beside each choice that nothing checks it. `outlook/README.md` gets a third exception beside SharePoint's two. With the switch on, answers carry `screen: unscreened`. They are not added to the page's count of unscreened mail, which would lose its meaning.

What remains: a colleague pastes text from outside, or their account is taken over; and in a chat the person allowed, someone from outside writes to the agent directly. The limits on what agents may send stay as they are, and the guide says both.

Screening the allowed chats is a possible later change. Notes for it: judge only messages not judged yet and store the result per message, since fixed groups shift with each new message; give chats their own daily limit and their own store; and give the judge a wording for chats and measure it.

### D10. No skill
The three tool descriptions say what is needed. SharePoint has a skill because a file can't be printed; nothing here is like that.

## Risks / Trade-offs

- [Microsoft's page stops sending the token, for days or for good] → Only Teams stops, with a reason on the page. P1 repeats five times, but can't show how it behaves over weeks.
- [The token can send messages and write files as the person] → `GET` only, four kinds of address, held by a test. The guide says that this limit is ours.
- [Findings from other people's tenants don't hold on ours] → The probe comes first, and three of its answers stop the change.
- [A chat should have been private, and agents could read it from the moment Teams was connected] → The page says so before connecting, and it can be marked at any time. What an agent already read stays in its conversation, and the page says so.
- [A new private chat is readable from its first message] → The page says that new chats are included. Marking a person rather than a chat is a possible later change.
- [Colleagues don't know] → Said on the page and in the guide, before the person allows it.
- [Meeting chats are often left out] → The person can allow each one. Stated in the tools' descriptions and the guide.
- [Someone from outside writes text meant to mislead an agent, in an allowed chat] → Nothing checks it. The person allows single chats, never all at once, with the warning beside the choice, and what agents may send stays limited.
- [Checking members costs requests] → Members are kept for 5 minutes, and most chats need none beyond the list. Sign-in names are kept for a day, and asked for 15 at a time, which the probe showed to work.
- [An outside account without `#EXT#` in its sign-in name, for example one an admin renamed] → Not caught when the chat doesn't mark it either. The guide says how people from outside are recognized.
- [Agents take "nothing found" for "never said"] → The answer always says how far it looked.

## Migration Plan

1. The upgrade changes nothing visible: Teams is off, and `session.enc` is read as before.
2. Rollback: the earlier image ignores `teams.enc` and the new keys of `policy.json`, and drops the keys on its next save, so Teams is off after upgrading again. The sealed file stays on the volume until the person turns Teams off or disconnects after upgrading again, or the stack is removed.

## Decisions during implementation

**What the person decided on 2026-12-28:**

- **Agents may read all chats except those with people from outside (D4).** Chats with people from outside were to wait until they can be screened; changed on 2026-12-29, below. Marking a chat private stays, as something the person can do and need not: with none marked, every chat inside the organization is readable.
- **Groups 2 to 6 are built on the `sharepoint` branch,** before `sharepoint-read-only` is merged.
- **Read marks and status (P5) are checked by hand on a test build.** See below.

**What the person corrected on 2026-12-29:**

- **No step between connecting and reading (D4).** The first build kept a review of the chats, with a second button that let agents in. The answer of 2026-12-28 had not asked for it, and this document recorded it as if it had. Chats inside the organization need no approval.
- **A chat with people from outside is readable once the person allows that chat, without screening (D5, D9).** This replaces "wait until screening is supported".

Still open in group 1: P6's exact fields and P7's later renewals. The build takes the fields from Microsoft's documentation, leaves out what it doesn't know, and both are checked on the test build (task 6.3).

**Task 1.1:** the second account, the outsider and the guest are still open.

**Answers so far** (one real tenant):

| # | Answer |
|---|---|
| P1 | **Pass.** 5 runs of 5, over one session, each within the 35 s. Graph's token, with `Chat.Read` and `Chat.ReadWrite`, came after 14.4 s and 13.5 s (the other three were not timed); Outlook's, in the first, after 1.7 s. `graph.microsoft.com` was still refused by the proxy: the browser shows the request before it leaves |
| P2 | **Pass.** From `httpx`, listing a chat and asking for its messages both answered 200 |
| P3 | **Pass with the directory check (D5, step 5); not without it.** 34 chats (there are more), 39 people. 2 outside accounts had this tenant's id and no guest role; the directory's sign-in names showed them (`#EXT#`). Neither had an address of the mailbox's domain. The directory gave a sign-in name for all 31 people looked up, 15 ids a request (`$filter=id in (…)`), 3 requests. **In these chats the check changed nothing:** 28 were allowed with and without it, as the 2 were only in chats left out for another member. It matters for a chat where such a person is the only one from outside. 138 members came in one answer, so the limit of 25 is not per answer; no chat had 25, so a cut-off list was not seen |
| P4 | **Pass, on 2026-12-28.** One search for an ordinary word, with Outlook's own token, at `https://substrate.office.com/searchservice/api/v2/query`, answered 200. `sent<date` in the query worked: all 25 hits were over 6 months old. All 25 held a chat id and a message id and named their thread type `chat`; Graph gave the 3 messages asked for by those ids (200). `outlook.office.com` was not tried. **D8's first form is built, and P8 is not needed** |
| P5 | **Not measured.** The person moved it to a check by hand on a test build (task 6.3) |
| P7 | Only the token's life: 1,440 minutes (24 hours) left when it was captured |

**P3 stopped the change on 2026-12-27, and the person decided to go on with a check in the directory** (D5, step 5). The specs, D5, D7 and tasks 4.1 and 4.2 were changed for it. It was then probed for everyone in the first 34 chats, and held.

**P5 no longer holds up the build.** On 2026-12-28 the person decided to check read marks and status by hand on a test build. The requirement stays ("Reading leaves no trace in Teams"), and so does the stop: if reading marks messages as read or changes the status, the change isn't released. The cost is that groups 2 to 6 may then have been built for nothing. Until that check, no doc may say that reading leaves no trace as something that was tested.

**Built (groups 2 to 6), 2026-12-28.** Against a fake Graph and a fake search only. What differs from the plan, and what it settled:

- **A sign-in gives Graph's token 30 s after Outlook's, not 15 (D2).** The one run took 12.7 s. The wait ends as soon as the token comes, and mail is stored before it starts.
- **After a renewal that found no token for Teams, calls don't try again for ten minutes, nor after Graph refused the token that a renewal brought.** Otherwise each Teams call would hold the sign-in browser for 35 s, and mail with it. The page's "Try again" and a sign-in do try.
- **Mail that waits behind a Teams renewal goes on as soon as that one stored Outlook's token,** without a renewal of its own.
- **The search names no thread type (D8).** Whether the filter works was not probed, and it would protect nothing: D5 refuses channels by their id and kind. The cost is that channel hits use up some of the rows of a search.
- **A match with parts that were left out is given only if every word and phrase of the query is in what is given, as whole words.** Otherwise an agent could learn what a forwarded message says by searching for it. So for such a message a query with `OR` misses it when only one word is in it, and "meetings" doesn't find "meeting". A person's name is compared by whole words too.
- **A search that stopped early says so, also when it found nothing (D8).** With over 200 matches that are all left out, that tells an agent that there are many. The spec asks for the notice, and leaving it out would present an incomplete search as finding nothing. The README and the guide name this limit.
- **A search never renews Outlook's token when Microsoft refuses it while it is still good.** Such a refusal can be the search's own, and a renewal could mark mail's sign-in as expired.
- **A search counts the wait for its turn as its time, and stops in the middle of a page 5 s before the tool's limit,** to give what it found.
- **An answer is filled up to 27,000 characters of its whole text, not to 32,000 of the messages' (D6).** Lettuce passes on only the first 30,000 characters of a tool's answer and cuts the cursor first (`outlook-mail-cursor-paging`). Lists and searches are filled the same way, and `tests/test_answer_size.py` goes through every page. One very long message with many files can still pass it.
- **A search uses Outlook's token while it has 30 s left when a renewal could not run or ran out of time,** as mail does.
- **The list of chats answers 503 when they can't be loaded:** Cloudflare puts its own page in place of a 502.
- **`from:` in the search query, for a person, was not probed.** The sender is compared here too, so a wrong person never comes through, but the filter could find nothing. To check in task 6.3.
- **Members and the last message are asked for in one request, and in two when Graph refuses that.** Microsoft's documentation shows each alone. To check in task 6.3.
- **At most two Teams calls run at once (D7).** Ten large answers together went over the container's 256 MB in the memory check and took mail down. A chat is also read message by message now, and reading stops when the answer is full. With both, the peak is about 180 MB, with ten downloads running.
- **The list of chats is a page of its own, `/outlook/teams`,** since it asks Microsoft: the Outlook page must open when Microsoft is slow. Its form names the account and the choices it was shown for, so a page left open from another mailbox, or from before a change, saves nothing: it would put back a permission the person took away. "Connect Teams" names the account too, since it lets agents read.
- **Every chat in the list can be kept private, those with people from outside included,** for when the last of them leaves and the chat would open by itself.
- **An allowed chat that holds only colleagues now still shows its permission,** so that it can be taken back before someone from outside joins again. The page words it that way, since taking it back doesn't close the chat: keeping it private does.
- **A message that the organization's rules block for readers is left out.** D6 didn't name that case.
- **`teams.cloud.microsoft` was already reachable for the sign-in browser,** through `cloud.microsoft` in the fixed list that Outlook needs. This change adds only `graph.microsoft.com`.

- **The probe runs on a stack the person already uses, not on `lollito`,** at their request and with their OK for each step. It changes no file or setting there, so the full message tests wait until there are test chats.

- **The probe can print only numbers, yes, no and words of a fixed list.** Everything else Microsoft sends is counted as "unlisted", field names and types included, since a tenant's data could be in any of them. An unlisted word that matters for D6 has to be looked up by the person. An error gives only its line in the probe.
- **It reads the kept session and never writes it.** `SessionStore` deletes a file it can't read, so the probe opens `session.enc` itself. The sidecar's own later renewals (P7) are checked through the running service, not by the probe.
- **`graph.microsoft.com` was not allowed in the proxy for the probe.** The token is seen without it, so no setting had to change. The probe's own requests don't go through that proxy.
- **It reads the text of test chats only**, known by fixed names, plus at most three recent one-to-one chats to find the one with a marker. The exception is P8, which has to read many chats, and runs only if P4 fails.
- **P4 tries Outlook's token at two addresses**, `substrate.office.com` and `outlook.office.com`, because Outlook's own page may search at the second. A token for Substrate, if the page sends one, goes only to Substrate.
- **The probe can compare read marks (P5)**, from the chat's `viewpoint` before and after reading, but this was not run: see above.
