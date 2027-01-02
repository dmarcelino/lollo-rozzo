# Design

## Context

See proposal.md for why. What shapes the approach:

- **The sidecar sees each message as an agent asks for it.** Gmail triggers polls and screens ahead of time. Here the verdict is needed inside a tool call, which Lettuce's MCP bridge ends after 120 s. A list returns up to 50 messages (`MAX_PAGE`).
- **The mail screen** takes one email per request and answers with a level and codes. Its judge runs 4 calls at once, and its 20 seconds include the wait for a free place. It allows 500 model calls a day for each caller by default, then answers from the fixed checks alone.
- **`lollo_common.mailtext`** holds the extraction and the limits, with a contract for a caller that gives agents text: analyse the request actually sent, hand over `shown_blocks` only, put them through `visible()`, never fall back to the plain body.
- **Microsoft Graph** returns one body for a message, HTML or plain text, never both. The list calls already return whole messages, body included, because they use no `$select`. `internetMessageHeaders`, which holds the sender check's result, comes only when it is selected.
- **Agents can move mail** at the `organize` level. A message id can change on a move, and a folder says nothing about where a message came from.

## Goals / Non-Goals

**Goals:**
- One place in the sidecar that turns a Graph item into what an agent may see, used by every tool that returns text.
- No text reaches an agent that the judge was not given, unless it is marked `unscreened`.
- Hidden text is gone for every stack, without a model and without a switch.

**Non-Goals:**
- A boundary. Mail written to pass the checks passes. The levels and the allowed recipients stay the controls.
- Screening ahead of time. The sidecar does not poll the mailbox.
- A second policy engine: the levels of access (`levels.py`) are untouched.

## Decisions

### D1. Two layers, the first without a switch
`_to_text` is replaced by `analyse`, `shown_blocks` and `visible()`, always. Only the verdict depends on the switch. *Why:* leaving out hidden text needs no model, sends nothing anywhere and has no false alarm worth asking the person about. *Alternative:* both behind the switch. That keeps a known leak open for everyone who leaves screening off.

The request object is built in both cases, since `shown_blocks` must work on the text after `ScreenRequest.fitted()`. With the switch off it is never sent.

`body` holds the sender's own part, with `quoted` and `forwarded` beside it when there are any, so a code such as `hidden_text@forwarded` points at a field. `MAX_BODY_CHARS` goes: the limits are `mailtext`'s (12,000 characters a part, 32,000 in all).

### D2. One gate for every tool
A new module, `gate.py`, is the one way: given a Graph item, it returns the view an agent may have (delivered, withheld or pending). `screening.py` only turns the item into the screen's request and into readable text, `senders.py` says who sent it, and `screenstore.py` keeps what was decided. Every tool that returns a subject, text, attachment or attachment name goes through it, and so do the two draft tools. The tools stop reading `subject`, `bodyPreview` and `body` themselves; a test reads the module's source and fails if they do. *Why:* the side doors (lists, search, attachments, drafts, free time) are where a check per tool would be forgotten.

| Tool | With screening on |
|---|---|
| `read_message`, `list_messages`, `search_messages` | the gate's view |
| `list_attachments`, `download_attachment` | fetch the message, then refuse when it is withheld |
| `create_reply_draft`, `create_forward_draft` | the same; a draft quotes the message |
| `list_events`, `read_event` | the gate's view, with no sender (D8) |
| `find_free_time` | no subject for an event someone else organizes |
| `list_tasks`, `read_task` | no title or text in the flagged-email list (D9) |
| `move_message`, `mark_read`, `set_flag`, `set_categories`, `send_draft`, calendar and task writes | unchanged: they return no text |

### D3. What each verdict gives
A pure function beside `decide` in `lollo_common.mailscreen`, tested row by row:

| Verdict | Trusted | Stranger | Released stranger |
|---|---|---|---|
| clean, complete | deliver | deliver | deliver |
| suspect or high, complete or not | deliver with codes | **withhold** | deliver with codes |
| clean but incomplete, or no verdict | deliver `unscreened` | deliver `unscreened` | deliver `unscreened` |
| `NOT_SCREENED` (no request could be made) | deliver with the level | **withhold** | deliver with the level |

*Why withhold from `suspect`:* on the public sets `suspect` and above holds 91.5% of the injections and 9.0% of the harmless mail, and `high` alone 33.1% and none. A warning beside the text would not do the same: the agent has then read it. This is the person's decision (2026-12-16), and it matches how Gmail triggers holds runs.

*Alternative:* withhold every stranger's mail until released. It closes the gap that `clean` leaves, at the price of a release for each first contact. It could become an option later.

`decide` itself is not reused: its answers are Gmail actions.

### D4. Content decides identity, not the message id
The key of a verdict, a withheld item and a release is the SHA-256 of the request without `caller_ref` and `own_part_trusted`: sender, whether it was verified, reply-to, subject, bodies, attachment names and types. A verdict's key adds `own_part_trusted`, since the level depends on it.

*Why:* a move changes the id, and an id-keyed release or verdict could be shaken off by moving the message. The same content always means the same decision. A different email from the same sender is a different key, so a release never covers the next one. *Alternative:* Graph's immutable ids. They would change the ids agents already hold, and say nothing about changed content.

This needs Graph to return the same body each time, in a list as in a read. If it did not, the same message would be screened again and a release would not hold: more clicks, never a leak. Task 8.1 checks it.

Attachment names need a call of their own for each message that has attachments, in a list too (`$select` without the content). Whether a list can carry them is not documented. Attachments shown inside the text (`isInline`) are not announced by `hasAttachments`, and a request holds 20 names. The tools give the name of an attachment only when it was in the request, so an inline one, or the 21st, comes without its name.

`caller_ref` is limited to 64 characters of `[A-Za-z0-9_-]`, which a Graph id is not, so the sidecar sends the first 32 hex characters of the key.

### D5. Exchange's sender check
`sender_verified` comes from headers Exchange wrote when it delivered the message:
- **Outside mail:** the topmost `Authentication-Results`, with `dmarc=pass`, `compauth=pass` and a `header.from` equal to the sender's domain, and without a server name in front (Exchange writes none; other mail servers do). Anything below it came with the message. `dmarc=bestguesspass` (a domain without DMARC) does not count.
- **Inside mail:** `X-MS-Exchange-Organization-AuthAs`, when every one of them says `Internal` and the topmost result, if there is one, does not say that DMARC or `compauth` failed. `X-MS-Exchange-CrossTenant-AuthAs` never counts: it speaks of the sender's organization, which can be a stranger's.
- Otherwise, or when anything contradicts: not verified.
- An address that is missing or can't be read: the screen is told of no sender and can't report one, so the gate adds `sender_unverified` itself and the message is at least `suspect`. The person decided this on 2026-12-17.
- A reply-to address that can't be read: the screen is not told of it either, so the gate adds `reply_to_differs`, as Gmail triggers does. One refused only because its name is too long is judged by its domain. The content key (D4) then also holds the unread addresses, so a release covers only those.

*Where this comes from.* Microsoft's pages on message headers in Microsoft 365 give the result words, their formats and `compauth`. Removing `X-MS-Exchange-Organization-*` from untrusted mail is documented for Exchange Server 2013. I found no page that says it of Exchange Online, nor one that says what happens there to an `Authentication-Results` header that came with the message.

**Not checked on a real mailbox.** None was at hand (2026-12-16), and the person decided to build against a mock made from that documentation. Two things can be wrong, and they fail in different ways:
- *A genuine sender is not recognised.* Then nearly every stranger's mail is withheld: visible at once, and safe.
- *A forged header is believed.* Then mail that names a trusted address arrives with a warning instead of being withheld. The rules above take the stricter reading at each point for this reason.

Task 8.1 checks it on a real mailbox before screening is recommended to anyone, and the guide says until then that it has not been.

*Sent mail and drafts* have no delivery headers. A draft is known by Graph's `isDraft`. A sent copy is known by its sender being the connected account while it has no `Received` or `Authentication-Results` header, which a delivered message always has. The folder is never used, since an agent can move a stranger's mail into Sent Items.

### D6. Waiting inside a tool call
- At most 4 requests at once from this sidecar, so its own requests don't use up the judge's 20 seconds waiting in line. Lists use at most 3 of them, so a read never waits for a list, and a read takes its message out of a list's line.
- At most 200 items wait. Past that, a list's items are `pending` and not asked.
- A message whose attachment names can't be listed is `pending` in a list and an error in a read, since the screen would not see all of it.
- An incomplete or missing verdict is used again for 5 minutes by lists only. A read always asks again.
- No answer takes nothing back: an item on the withheld list stays withheld when the screen fails later.
- A list makes at most 3 requests of its own to Graph at once (attachment names, missing headers), since Exchange takes about 4 for one mailbox.
- A call keeps the switch as it was when it began. Turning it off, or disconnecting, ends what is queued, so nothing more goes to the model.
- A single read waits up to 30 s, as Gmail triggers does, and then delivers `unscreened`.
- A list waits up to 60 s in all. What is not judged by then is listed as `pending`, without subject or preview. Its screening goes on, so the next call has the verdict.
- The same content asked for twice at once is screened once.

*Why `pending` and not `unscreened` in a list:* nothing failed. Delivering 40 unread subjects because an agent asked for 50 would let a long list get round the screen. The agent can still read any one of them.

### D7. What is stored
`/data/screening.db`, SQLite, like Gmail triggers' store:
- the switch and the trusted list, at most 200 addresses;
- which items went out unscreened in the last day, by key, for the count on the page;
- complete verdicts by key, for 30 days and at most 5,000. An incomplete verdict is kept for 5 minutes in memory only, so mail is screened again once the model is back;
- withheld items by key: kind, mailbox, sender, date, one-line subject, codes, for 30 days after an agent last met them and at most 500. The subject is there for the person, who could not choose without it;
- releases by key, without a date limit, the oldest dropped over 5,000.

Never a message's text. Deleted rows are overwritten (`secure_delete`). A file that can't be read stops the service: starting without it would turn screening off unseen. The volume is mounted by this sidecar only and `backup` does not copy it. Rows are tied to the connected account and deleted when another one is connected. The trusted list stays, as the other settings do.

### D8. Invitations
An event gives the screen no sender check: nothing like the mail headers is in Graph's answer. The request goes out with an empty `sender`, which gives no `sender_unverified` code. With it every invitation would be `suspect`. The location follows the subject in the request's subject, since the request has no field for it and it is as free as the subject.

An organizer is therefore never trusted, and a flagged invitation is always withheld. Times and the organizer's address stay, so an agent can still plan around it. Events the person organizes (Graph's `isOrganizer`) are not screened; task 8.1 checks that an invitation from outside can't set it.

The invitation email itself is an ordinary message and is screened as one, with its sender check.

### D9. The flagged-email task list
Outlook makes a task for each flagged email, with the email's subject as its title. An agent with `organize` can flag a withheld email and read its subject there. With screening on, the sidecar returns that list's tasks (`wellknownListName: flaggedEmails`) without title and text. A list id the account doesn't name counts as that list. *Alternative:* screen the title. A subject alone can be clean while the email is not, so the withheld subject would come out.

### D10. The screen's client moves to `lollo-common`
`ScreenClient` in `gmail-triggers/` becomes `lollo_common/screenclient.py`, unchanged but for its logger's name, and both callers import it. *Alternative:* a copy in `outlook/`. The two would drift in how they treat a malformed answer, which decides between `unscreened` and a verdict. The package is rebuilt for D3 anyway.

### D11. Wiring
`SCREEN_SOURCES` gains `OUTLOOK lollo-outlook`, `compose/mail-screen.yml` gains the `lollo-outlook` profile and `SCREEN_TOKEN_OUTLOOK`, and `compose/outlook.yml` gains `SCREEN_TOKEN` and `SCREEN_URL`. `ensure_screen_tokens`, `check_screen_secrets` and `check_mail_screen` already work from the list. Both services are on the default network. Agents reach the sidecar, never the screen.

### D12. The page
A section on `/outlook/` with the switch, the trusted list, the withheld items and how many were unscreened in the last day. It has its own forms and routes, so saving the access policy cannot reset it. Subjects are shown through autoescaping, as one line. The pages keep the checks they have now (`admit`, Origin, CSRF).

## Risks / Trade-offs

- **[Exchange's headers are not as documented]** → The strict reading of D5, a switch that is off by default, the note in the guide, and task 8.1 on a real mailbox before screening is recommended.
- **[A list gives no headers]** Headers are asked for only while screening is on. If Graph leaves them out of a list, the same message gets one verdict in a list and another in a read. → Not verified, so safe, with one exception: `is_own` reads the lack of delivery headers as the person's own sent copy, and a forged copy of their address would pass as one. So for a list's item from the person's own address without headers, the message itself is asked for. Task 8.1 checks that a delivered message read alone always has them.
- **[False alarms]** About 9% of harmless mail on the public sets, 28% in the set most like marketing mail, and those sets hold no HTML. → The switch is off by default, a release is one click, regular senders go on the trusted list, and task 8.2 counts the share on a real mailbox before it is recommended.
- **[`clean` injections reach agents]** 8.5% on the public sets. → The untrusted note stays on every answer, and the docs say it.
- **[A flood uses up the daily cap, and the rest goes unscreened]** → The fixed checks still withhold mail with hidden text or an assistant addressed. Verdicts are reused, only mail an agent asks for costs a call, and the page shows the count.
- **[Company mail goes to a model]** Every email an agent lists is sent to the operator's endpoint. → The page and the guide say so before the switch is turned on. The operator chooses a local model or one the company allows.
- **[An agent learns about withheld mail by searching for words in it]** It can see whether a withheld message matches. → Accepted: it learns nothing it did not guess, and gets no text to follow.
- **[Attachments]** Their contents are not screened, for any sender. → Documented. They are refused while the message is withheld.
- **[The agent works with less text]** The middle of a part over 12,000 characters is left out, where today a body is cut after 20,000. → A field says so.
- **[Agents tell the person to release]** An agent could be talked into asking for it. → The page shows the codes next to the button, and the skill tells agents to report a withheld mail and not to press for it.
- **[Every lollo image is rebuilt]** → As with any change to `lollo-common`; the vault is locked until its person opens it.

## Migration Plan

1. Archive `screen-mail-for-injection`, then `close-mail-screen-gaps`. This change's delta for `mail-screen/verdicts` needs that spec to exist.
2. Release. The first `up` makes `SCREEN_TOKEN_OUTLOOK`, recreates `lollo-outlook` and starts `lollo-mail-screen` on stacks that have only Outlook. Hidden text is left out from then on. Nothing is screened until a person turns the switch on.
3. The operator sets the model if Gmail triggers did not already need one.
4. **Rollback:** turn the switch off, or go back to the earlier release. Nothing in the mailbox was changed. `screening.db` is ignored by an older image.

## Open Questions

- Whether 60 s for a list suits a slow local model. It is one constant, set after task 8.2.

## Skipped checks

The person skipped tasks 8.1 and 8.2 on 2026-12-27, so nothing here was checked on a real mailbox. The guide keeps its note that the sender check has not been tried on one, and screening stays off by default. These stay unconfirmed:

- **The sender check (D5):** that Exchange Online's headers read as documented for outside, inside and forged mail and in a shared mailbox, and that it removes or outranks a forged `Authentication-Results` or `X-MS-Exchange-Organization-AuthAs` that came with a message.
- **Headers:** that drafts and sent copies have no delivery headers, that a delivered message read alone always has them, and that lists, searches and their later pages return them. Without them nearly every message there gets `sender_unverified`.
- **The content key (D4):** that the same message gives the same key in a list, in two reads and after a move. If not, a release does not hold.
- **Invitations (D8):** that an invitation from outside can't set `isOrganizer`, which would leave it unscreened.
- **Unreadable addresses:** what the API gives for a sender or reply-to address it can't read.
- **Flagged email (D9):** that Outlook REST v2.0, which the sidecar calls since `outlook-rest-streamed-signin`, shows no flagged email in its task folders. It has no `flaggedEmails` list, and its folders are read as ordinary ones.
- **With an agent and a model:** that no injected text reaches an agent from a withheld email in a whole stack, how much of a real week's mail is withheld, `pending` or `unscreened`, and whether 60 s suits a list with a slow local model.
