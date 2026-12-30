# Proposal

## Why

Agents can read the person's Teams chats but have no way to reach them there. An agent that finishes a job, notices something, or prepares an answer to a colleague's message can only say so in Lettuce, away from Teams. Teams has a chat with oneself, which suits both: an alert waits there as unread, and a draft can be copied from it into the right chat.

Writing to colleagues is a much larger step, since it speaks for the person to others. Writing only to the person gives most of the use without it.

## What Changes

- Teams gets a second level, **`self-messages`**, after `readonly`. The name follows calendar's `self-events`. Off stays "not connected".

| Level | Adds |
|---|---|
| `readonly` | Listing, reading and searching the chats the person allows, as today |
| `self-messages` | Writing to the person, in their own chat with themselves |

- Connecting Teams still gives `readonly`. The person raises the level on the Outlook page, which says what it adds.
- A new tool sends **one message to the person**. It takes the agent's name and a text, and no recipient, so no agent can write to anyone else with it.
- Every message starts with a line in italics, `from <agent>:`, written by the sidecar. Without it, the message would look like one the person wrote. The name is what the agent says it is: the sidecar can't check which agent calls.
- The text can hold **simple styles**, written in Markdown: bold, italic, strikethrough, lists, quotes and code. Everything else is shown as typed. A link always shows its full address.
- After sending, the sidecar **marks the chat unread**, so that the message waits for the person like a colleague's would.
- A message whose outcome is unknown is never sent again.

For example, with the agent's name `Lucius`:

> *from Lucius:*
> Remember to buy the **milk**

### Not in this change

- Writing to anyone else, in any chat or channel, also with the person's approval for each message. A later level, `send`, could follow.
- Reading the person's own chat back. It may hold the person's notes, and stays closed as today.
- Editing or deleting a message once sent, reactions, mentions, files, pictures and cards.
- A push notification. Whether Teams itself notifies the person is recorded (design.md, S7), not promised. If unread turns out not to be enough, a notice through `lollo-notifications` is a possible next step.

## Capabilities

### New Capabilities
- `outlook/teams-self-messages`: writing to the person in their own Teams chat: who it can reach, how a message is marked as an agent's, its styles and links, marking the chat unread, and what is said when the outcome is unknown.

### Modified Capabilities
- `outlook/teams-connection`: Teams gets levels, set on the page after connecting; the page says what `self-messages` adds; a token that can't send says so; and the guide no longer says that Teams is only read.
- `outlook/teams-reading`: "The Teams tools only read" becomes a rule about the reading tools.

## Impact

- **Code:** `outlook/src/lollo_outlook/`: a writer and a formatter of their own, the new tool, the policy's levels, the service and the page. The reading client stays `GET` only. One new dependency, `markdown-it-py`, to read Markdown.
- **Rules:** this is the first write to Teams. The rule in `outlook/README.md` and AGENTS.md's Outlook line that forbid any write there change to allow exactly two requests.
- **Stack:** no new container, network, volume, secret, profile, tunnel route or MCP entry. `compose/outlook.yml` and `check_outlook` should not change.
- **Undocumented part:** Microsoft's API reference doesn't document the id of the person's own chat, `48:notes`. It is tested live before anything is built, and Microsoft can end it at any time. Reading would go on.
- **Docs:** `docs/outlook.md`, `outlook/README.md`, `outlook/DESIGN.md`, AGENTS.md, ARCHITECTURE.md, `docs/architecture.md`, `docs/operations.md` and `README.md`.
- **Release:** the check that reading leaves no trace (openspec change `teams-read-only`, task 6.3) is still open and still holds up any release with Teams.
