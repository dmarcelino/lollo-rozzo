# Design

## Context

See proposal.md for the motivation. What shapes the approach:

- `teams_client.py` has one method that sends, and it sends `GET`. The rules in `outlook/README.md` and AGENTS.md forbid any write to Teams.
- `planner_writer.py` is the pattern for a write with the same Graph token: a class of its own, fixed addresses, bodies built from named fields, and nothing sent twice unless Microsoft answered 401.
- In the live test of `teams-read-only` (P1), the token held `Chat.Read` and `Chat.ReadWrite`.
- `levels.is_chat_id` refuses `48:notes`, so the person's own chat can't be read today.
- No sidecar in this repo is told which agent calls it. Mini Apps takes the name as an argument and shows it as the agent's claim.
- A policy file is read leniently: an earlier build that finds `self-messages` in it treats Teams as closed.

What is known of Microsoft's side, none of it tried by us:

| Finding | Source | Basis |
|---|---|---|
| `POST /chats/{id}/messages` takes the delegated `ChatMessage.Send`, or the wider `Chat.ReadWrite` | [Microsoft's reference](https://learn.microsoft.com/en-us/graph/api/chat-post-messages) | Documented |
| `POST /chats/{id}/markChatUnreadForUser` takes the delegated `Chat.ReadWrite`, a user and a time of the last message read | [Microsoft's reference](https://learn.microsoft.com/en-us/graph/api/chat-markchatunreadforuser) | Documented, but not for this chat |
| Sending to `48:notes` gave a message id, and listing that chat's messages then showed it; `GET /chats/48:notes` alone answered 400 | [`Unique-AG/connectors` #2091](https://github.com/Unique-AG/connectors/pull/2091) | Their own test |
| The chat doesn't exist until the person has written to themselves once | [Microsoft Q&A](https://learn.microsoft.com/en-us/answers/questions/908538/chat-id-returns-unknown-error) | An employee's reply, 2022 |
| Whether such a message notifies the person | Nothing found | Unknown |

### What the probe must settle (task group 1)

| # | Question | Pass | If not |
|---|---|---|---|
| S1 | Does `POST /chats/48:notes/messages` work with the kept token? | 201, with an id and a time | **Stop** |
| S2 | Does the message land in the person's own chat, and only there? | The person sees it there and nowhere else | **Stop** |
| S3 | Does marking `48:notes` unread work, and show in Teams on a computer and on a phone? | Accepted, and shown on both | **Take it to the person:** alerts depend on it |
| S4 | After two messages in a row, does the chat stay unread? Does the second mark make the first count as read? | It stays unread | Mark from the first message still unread, if that can be told; else say what was found |
| S5 | Which tags of D4 does Teams show, is an address that is made a link opened as shown, does `@name` stay text, and does a draft copy cleanly into another chat? | All of D4 | Drop the style from D4 and the spec |
| S6 | What happens when the person has never written to themselves? | The chat is made | The tool and the page tell the person to write to themselves once |
| S7 | Does Teams notify the person? | Recorded only | The guide says what was found |
| S8 | How long may a message be? | One at D5's limit is taken | Lower the limit |

**Stop** means: record it here, build nothing, and take it to the person.

## Goals / Non-Goals

**Goals:**
- That a message goes only to the person follows from the code's shape: no argument reaches the address.
- What the person sees can't hide anything: no hidden text, no link that shows another address, no message that passes for the person's own.
- Reading Teams stays as it is, in code and in risk.

**Non-Goals:**
- A general way to send Teams messages, prepared for a later `send`. That level needs rules about recipients which don't exist yet.
- Proving which agent wrote.
- A daily cap. Microsoft's own limit is passed on; if an agent floods the chat, the person lowers the level.

## Decisions

### D1. A writer with two requests
`teams_writer.py` is a class of its own. It sends these two requests and no other:

```
 teams_message_user(agent, text)
        |
        v
 policy: self-messages, this account? --no--> refused
        |
        v
 format (D4) --empty or too long--> refused
        |
        v
 policy again, then
 POST /v1.0/chats/48:notes/messages
        |
        +-- 401 ------------> renew once, send once more
        +-- 4xx, 429 -------> not sent, say why
        +-- no answer, 5xx -> not known, never again
        |
        v 201
 POST /v1.0/chats/48:notes/markChatUnreadForUser
        |
        +-- anything but success --> "sent, may not show as unread"
        v
 "sent"
```

Both addresses are constants. The bodies are built there:
- the message: `{"body": {"contentType": "html", "content": <D4's result>}}` and nothing else, so no mention, attachment, importance or subject;
- the mark: the connected account's id and tenant from the session, and a time (D6).

It goes straight to Graph over HTTPS, with no proxy, redirect or cookie, like the reading client. `teams_client.py` keeps its one `GET` method, and gives the writer its token and renewal through a `with_token` like `planner_client.py`'s. Each call takes a turn in `service.graph_turn` and ends within `TEAMS_TOOL_SECONDS`.

*Alternative:* a `POST` method on the reading client. Then "Teams reading sends only `GET`" would rest on every caller instead of on the class.

### D2. The level
`LEVELS["teams"]` becomes `("readonly", "self-messages")`. Connecting sets `readonly`, as now, also after Teams was turned off at the higher level: the button says what connecting allows, and that is reading.

The page gets a small form of its own in the Teams section, with the two levels as radio buttons like Planner's. It is shown only while agents may read, so it can't open a stack that an earlier build left closed. It names the account and the level it was shown for, and an older page saves nothing. The form for chats doesn't touch the level.

*Names considered:* `self-chat` names a place, where most levels name what agents do; `self-notes` doesn't suggest an alert; `drafts` means something else for mail, where a draft sits in its thread ready to send. The person chose `self-messages`.

### D3. The name is a required argument
The tool takes `agent` and `text`. The name goes through `one_line` (80 characters, as in Mini Apps) and is escaped, never read as Markdown. An agent can give another agent's name. That is accepted: the line's work is to say that the message is not the person's own, and no agent can leave it out.

An argument the tool doesn't know is refused, as in `planner_write_tools.py`. An agent that adds a colleague's address must not believe that the colleague got the message.

*Alternative:* finding out the caller's name. Nothing in the call carries it, and an agent's process could set whatever we asked for.

### D4. Markdown in, a fixed set of tags out
Agents write Markdown without being told, so the text is read as that. `teams_format.py` parses it with `markdown-it-py`, with HTML off and only the rules needed here on, and writes the tags itself from the parser's tokens:

| Markdown | Tags |
|---|---|
| Paragraph, line break | `<p>`, `<br>` |
| Bold, italic, strikethrough | `<strong>`, `<em>`, `<s>` |
| Lists | `<ul>`, `<ol>`, `<li>` |
| Quote | `<blockquote>` |
| Code | `<code>`, `<pre>` |
| `[words](https://example.com/x)` | the words, then the address in parentheses |
| `http` or `https` address | `<a href="…">` around that same address |
| Anything else | escaped, as typed |

- `href` is the only attribute there is, and its value is always the text between the tags.
- The library's own HTML output is not used. A token this module doesn't know becomes escaped text, so an update of the library can add nothing.
- Characters a reader can't see are taken out first, with the function the readers use.
- The first line is `<p><em>from Lucius:</em><br>` and then the text. When the text starts with a list, a quote or a code block, the line is a paragraph of its own.

*Alternatives:* a small parser of our own saves a dependency, but nesting and emphasis are easy to get wrong, and slow patterns in regular expressions are a known trap. Letting agents send HTML and cleaning it means deciding what is safe; here nothing of theirs is ever markup.

### D5. Limits
A text has at most 8,000 characters, and the finished HTML at most 24 KB, since escaping makes it longer. Both are refused with the limit and never cut: half an alert or half a draft can mislead. S8 checks the figure.

### D6. Marking unread
Microsoft's call takes the time of the last message read and counts what came after it as unread. The sidecar gives the time Graph gave the new message, less one millisecond. It is asked once. A failure is told to the agent as "sent, may not show as unread", since an agent that hears "error" sends again.

If the call's time runs out between the two requests, the answer is the same. If it runs out during the first, the outcome is not known.

### D7. The chat stays closed to reading
`is_chat_id` keeps refusing `48:notes`, so reading and searching need no change. An agent therefore can't check whether an unknown message arrived: the answer says that the user can look. Opening the chat for that would show the agent whatever the person notes there.

## Risks / Trade-offs

- [A misled agent writes to the person, with a link to a harmful site] → The first line says it is an agent's, links show their address, and the guide says to treat such a message like one from a stranger if it asks for a sign-in or a payment.
- [An agent uses another agent's name] → Said on the page, in the guide and in the tool's description.
- [The person copies a draft without reading it] → The guide says to read it first: it may rest on text from other people that nothing checked.
- [Microsoft changes what `48:notes` means] → It is one constant. S2 shows where it leads on the day of the test and proves nothing later; the README names this as a dependency on something undocumented.
- [A tenant that keeps or reviews Teams messages keeps these too, as the person's own] → Said on the page and in the guide.
- [`markdown-it-py` runs in the container that holds the tokens] → Pinned like the others, pure Python, and it gets only the text. Its output is never used as HTML.
- [Marking unread also counts older messages of that chat as read] → S4.

## Migration Plan

Nothing changes on an upgrade: the level stays `readonly`. Going back to an earlier build with `self-messages` set closes Teams until the person turns it off and connects it again, which the page of that build says.

## Decisions during implementation

- **Groups 2 to 5 wait for the probe.** The proposal says that the undocumented chat is tested live before anything is built, a failed S1 or S2 stops the change, and S3 goes back to the person. Building against a fake Graph first would decide that for them.
- **The probe is one step per run (task 1.2):** `check`, `first`, `alert`, `pair`, `styles` and `long`, six messages in all, so that the person can look at Teams between them. The first is sent without the mark, to see whether a message to oneself shows as unread or notifies by itself.
- **It sends only the two `POST` requests of D1, and never `GET`,** so nothing the person noted in that chat is read. Whether a message landed there and nowhere else is for the person to see.
- **It repeats nothing, not even after a 401, and doesn't renew the token.** It stops when the token has less than five minutes left.
- **It is piped into the container's Python,** so that it leaves no file there. The messages stay in the chat: the probe can't delete.
- **S8's message is at both limits of D5 at once:** 8,000 characters, and exactly 24 KB (24,576 bytes) of HTML.
- **S6 can only be answered by a test account that never wrote to itself,** and only by the first message.

**Results so far** of a live test with one plain message:

| # | Result |
|---|---|
| S1 | **Pass.** 201, with an id, a time and `48:notes` as the chat's id. `Chat.ReadWrite` is enough. The answer gave the HTML back as it was sent |
| S2 | **Pass.** The message was in the test account's own chat only |
| S3 | **Pass.** The mark was accepted (204, with the time of D6), and the chat showed as unread. Task 5.4 checks both a computer and a phone |
| S4, S5, S6, S8 | Not tested |
| S7 | Teams showed **no notification** |

**The build rests on S1 to S3.** S4, S5 and S8 are tested with the built sidecar (task 5.4), before any release, which needs more messages (task 1.1). D4, D5 and D6 stay as written until then, and no doc may say that those three were tested. For S6, an answer that the chat isn't there tells the agent that the user may first have to write to themselves once in Teams.

**Skipped (2026-12-30).** The person chose to archive the change without the rest of the live test (tasks 1.1, 1.3, 1.4 and 5.4). S4, S5, S6 and S8 are not tested, S3 was not checked on a computer and a phone apart, and no message was sent with the built sidecar. D4, D5 and D6 stay as they are, unconfirmed, and no doc or release note may say that they were tested.

**The build** (deviations from D1 to D7, none of which changes a requirement):

- **More characters are taken out than the readers take out (D4).** `visible` leaves zero-width spaces, direction marks, soft hyphens, fillers and most joiners, and the spec asks for no character a reader can't see. A joiner between two characters from Arabic on, and one variation selector after a sign that takes it, stay: Persian, Indic scripts and joined emoji look different without them.
- **An address in the text is found by a rule of our own (D4)** and not by the library's `linkify`, which needs another package. The rule runs before emphasis, so that `__init__.py` in an address stays whole.
- **An address that isn't plain ASCII is shown and opened in its ASCII form** (`xn--…`, `%C3%A9`), so that a letter that only looks like another shows. One that is plain ASCII stays as typed.
- **A link's title is shown** after its address, since leaving out something the agent wrote without a word would mislead.
- **A numbered list that starts at another number than 1 is written out as lines with those numbers.** The tag needs an attribute for its start, and `href` is the only one there is. A language after a code fence is left out; anything longer there becomes the code's first line.
- **A text with too many lists and quotes inside one another is refused.** The library leaves out what is deeper than its limit without a word, and half a draft can mislead (D5).
- **A 408 or a redirect counts as "not known" (D1),** though they are a 4xx and not a 5xx: a server that gave up waiting says nothing about what it did.
- **A message Graph took without saying when is not marked unread:** the mark needs that time. The answer is the one for a failed mark.
- **The mark is never renewed for.** After a 401 on it the answer says that the chat may not show as unread.
- **A token that can send is kept before one that lasts longer,** and isn't given up for one that opens the same services but can't send. Outlook's page may send Graph several tokens, and the page would otherwise say that the account can't write.
- **A second 401 on a message rests writing alone,** for ten minutes. With the reading client's own rest, a refusal of writing only would have closed reading too.
- **An address in the text ends at a dash, an ellipsis or another mark beyond ASCII,** and at a square or curly bracket without its other half. Otherwise `https://example.com—see` would open another host.
- **`strict` in `planner_write_tools.py` takes a refusal in words,** so that an unknown argument is answered with "writes only to the user". It also no longer repeats what an agent gave, for Planner's tools too.
- **The page's level form was looked at** in headless Chrome with made-up data, at 1280 and 375 pixels, and used with the keyboard alone.
