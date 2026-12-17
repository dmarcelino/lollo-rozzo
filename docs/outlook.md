# Outlook

Each stack can connect **one Outlook mailbox** for its agents: mail, calendar and
tasks, plus read-only access to shared mailboxes. The person connects their own
signed-in Outlook web session with a bookmarklet, and decides on a web page exactly
how far agents may go — read only, organise, draft, send — and who they may send to.
It is opt-in, behind the `lollo-outlook` profile.

Unlike the Google Workspace integration, this needs **no app registration and no
admin consent**. It calls **Microsoft Graph** (the current, supported API), but it
gets its access token by reusing the sign-in your browser already has: the
bookmarklet hands over the refresh token the Outlook web app holds, and the sidecar
exchanges it for a Graph token under one of Microsoft's own apps (this is called
FOCI). Because that reuses an existing first-party sign-in, no admin has to approve
anything — but a strict tenant can still refuse the exchange (see the security
model), and where a normal Graph app registration is available, prefer it.

![You connect Outlook with a bookmarklet and set the limits; an agent's tool call reaches Microsoft only as far as they allow](diagrams/outlook-flow.svg)

An interactive version, [outlook-flow.html](diagrams/outlook-flow.html), opens in a browser from a clone of this repo.

How it is built and wired, for developers: [outlook/README.md](../outlook/README.md).

## Using it

1. **Open `https://<your lollo>/outlook/`** and sign in as usual; `<your lollo>`
   is your stack's lollo address, `<name>-lollo.<domain>`.
2. **Add the bookmarklet.** Drag the **Connect Outlook** link on that page to your
   browser's bookmarks bar. Expand "What the bookmarklet does" to read it first — it
   reads the sign-in your browser already holds for Outlook and sends it to your
   stack; it does not type your password and sends nothing anywhere else.
3. **Connect.** Open `https://outlook.cloud.microsoft/mail/`, wait for your mail to load,
   then click the **Connect Outlook** bookmark. A new tab opens on your Outlook page
   and connects the session. You only reconnect when your Outlook session really
   ends (days, usually), not every hour.
4. **Choose what agents may do.** On the Outlook page, set a level per service and
   save:

   | Service | Levels (least to most) |
   |---|---|
   | Mail | off · readonly · organize (move, flag, categories) · drafts · send · full (mailbox settings) |
   | Calendar | off · readonly · **self-events** (block your own time, no invitations) · full (invitations, RSVPs) |
   | Tasks | off · readonly · manage |

   - **self-events** lets an agent create or change events on *your* calendar with
     no attendees, so it can hold time but cannot invite anyone. Inviting needs
     **full**.
   - **Allowed recipients:** one address or `@domain` per line. Agents may only send
     to, or invite, these (your own address is always allowed). Leave empty for no
     restriction.
   - **Shared mailboxes:** one address per line. Agents may *read* these mailboxes
     and never write to them.

**What agents get of a message, event or task** is the text you would see when you open it. Text the sender hid is left out: white on white, a size of zero, comments, the description of an image. Text quoted from earlier mail and a forwarded message come apart from what the sender wrote. A very long part (over 12,000 characters) keeps its start and its end; the middle is left out, and the agent is told.

### Screening mail
An email can be written to steer an agent that reads it. With **Screen mail before agents read it** on (it is off until you turn it on), each email and invitation an agent lists, searches or reads is first checked for that, and one that looks like an attack is **withheld**: the agent learns who sent it and what kind of thing was found, and gets no subject, text or attachment. It is detection, not a guarantee ([Security model](#security-model)).

- **What is withheld:** flagged mail and invitations from anyone you don't trust. An email from a stranger in which nothing was found is delivered. An email whose sender's address or reply-to address can't be read is withheld too, whatever its text says.
- **Withheld from agents**, on the page, lists each one with its sender, its subject and what was found. Nothing is moved or changed in Outlook, so you can look at it there. **Release to agents** lets agents read that one item; another email from the same sender is checked again. An item leaves the list 30 days after an agent last met it, and comes back if one meets it again.
- **Turning it off** stops checks that are still waiting, and agents get all mail again.
- **Trusted senders:** full addresses, one per line, never a whole domain. Their flagged mail is delivered, with what was found. An address counts only when Microsoft's own check of the sender passed. Your own address is always trusted, so you can forward a suspicious email to yourself and ask an agent about it. An invitation's organizer is never trusted, because an invitation carries no such check.
- **Invitations** are checked like mail, their location included. Events you made yourself are not checked. Free time shows when you are busy, without the subject of an event someone else organizes.
- **Tasks made from flagged emails** are listed without their title and text, because the title is the email's subject. The agent has to read the email itself, which is checked. Other tasks are not checked.
- **A long list takes longer.** An email not yet checked after about a minute is listed as `pending`, without its subject; listing again a little later shows it.
- **When the check fails** (the mail screen or its model is down, slow or over its daily limit), agents get the mail marked `unscreened`, and the page says how many in the last day. If a fixed check had already found something, a stranger's email is still withheld, and an email withheld earlier stays withheld.

To stop, **Disconnect** on the page, or turn the `lollo-outlook` profile off.

## Running it
- **Turn it on:**
  ```bash
  lolloctl profiles <current list>,lollo-outlook      # e.g. cloudflared,search,lollo-outlook
  ```
  This routes `https://<lollo>/outlook/` (and the lollo's home page) to the Outlook service on every stack, on the stack's lollo address and its own Access application, then starts it. Each stack gets its own `OUTLOOK_SECRET` in `stack.env`, once: the key that encrypts the stored session. There is no Microsoft-side setup and no redirect URI to register. Dropping `lollo-outlook` from the list removes the route and the container, and leaves the data where it is.
- **Register it with the agents:**
  ```bash
  lolloctl mcp all      # adds outlook (and the other lollo servers that are on) to each Settings -> MCP
  ```
  `add` does this for a new stack, and `profiles` prints, for each stack, whether it is registered or the entry to add by hand. `mcp` adds `{"name": "outlook", "transport": "http", "url": "http://lollo-outlook:8000/mcp"}` once per stack (`OUTLOOK_MCP_REGISTERED` in `stack.env`), so a person who removes it keeps it removed; `mcp <name> --force` adds it again. An HTTP entry with that exact URL counts as Outlook whatever its name; a different server named `outlook` is left alone, and nothing is added (it says so). It then restarts the stack's BFF alone so agents see it. With `lollo-outlook` dropped from the list, `up` and `profiles` remove the entry they registered; if that fails, the next `up` or `profiles` retries it.
- **Mail screening** needs a model you choose; until you set one, people can't turn screening on. The profile also starts `lollo-mail-screen`, the one Gmail triggers uses, one per stack. Set `MAIL_SCREEN_URL`, `MAIL_SCREEN_MODEL`, the key and the daily limit as [Gmail triggers' guide](gmail-triggers.md#running-it) says; the limit counts Outlook and Gmail triggers apart. Every email and invitation an agent lists or reads then goes to that model, once for the same content: choose a provider you trust with that mail, or a model server on this host. The first `up` after the upgrade makes `SCREEN_TOKEN_OUTLOOK` in `stack.env` and recreates `lollo-outlook` and `lollo-mail-screen` once. Neither service logs a sender, a subject or text.
- **Data:** the sealed session, the policy, and screening's settings, results and withheld items (with their senders and subjects, never their text) live in the Docker volume `lollo-<name>_outlook-data`, not under `stacks/<name>/`. `lolloctl backup` deliberately does **not** copy it: reconnecting with the bookmarklet is cheap, and a backup should not carry a live mail credential. After a restore, the person reconnects, sets the policy again and turns screening on again. Connecting another account deletes the first one's results, withheld items and releases.
- **Removal:** `lolloctl remove <name>` deletes the volume, so removing a stack deletes its Outlook session and policy.
- **Isolation:** the Outlook container has a read-only root filesystem, no capabilities, no host mounts, and only the stack's default network (to Microsoft) and its internal `agents` network (where agents reach it). Its volume is mounted by nothing else. With `lollo-pipelock`, agents' calls to it bypass the proxy (`NO_PROXY`), and the service itself calls Microsoft directly, so pipelock never sees the token or the mail. `lolloctl check` refuses a stack where any of that is not true.

## Security model
What the Outlook connection protects, and what it does not.


- **The token stays in the sidecar.** Agents get MCP tools only; the bearer token
  and refresh material never reach them. They are sealed with `OUTLOOK_SECRET`
  (held only in the sidecar's environment, never on the data volume) on a volume no
  other service mounts — `lolloctl check` refuses a stack where one does.
- **The level and recipient list are the boundary, and they are real.** Every tool
  checks the policy before acting, in the sidecar, so an agent calling the endpoint
  directly cannot exceed its level or send to an off-list address. There is no
  in-app approval step; the level and the allowed-recipients list are the whole
  control.
- **This guards the account's identity, not your data.** The allowed-recipients list
  limits who the account mails or invites. It does not stop an agent reading what the
  level allows, and agent shells have their own network access. Email, event and task
  text is untrusted input: tools label it so and leave out text hidden from you, but
  a model can still be misled by what it reads, and a new way of hiding text can get
  through.
- **Mail screening is detection, not a boundary.** An email written to get past the
  fixed checks and the model gets past them, and an email delivered as `clean` is not
  proven safe. On public test sets with the model we measured, the screen flagged
  91.5% of the attacks and, wrongly, 9.0% of the harmless emails; your mail and your
  model will give other numbers. The level and the recipient list stay the limits, and
  no result relaxes them.
- **What screening does not cover.** What is inside an attachment is not checked, only
  its name and type. Mail an agent read before you turned screening on, or marked
  `unscreened`, has been read. An agent can ask you to release an item: look at the
  item in Outlook before you do.
- **The sender check has not been tried on a real mailbox yet.** It follows Microsoft's
  documentation, and was tested with made-up mail. Where the documentation leaves a
  point open, the check counts the sender as not verified, so a mistake there
  withholds more, not less. One case stays open: whether Microsoft removes a forged
  result that arrives with an email.
- **Supported API, unsupported way in.** The data calls use Microsoft Graph, which is
  current and documented. What is unsupported is *how the token is obtained* —
  reusing the browser's first-party refresh token (FOCI) instead of a registered app.
  That is deliberate (it needs no admin), but it is a grey-area use of Microsoft's own
  apps: a tenant can refuse it with Conditional Access, token-protection or
  first-party-app restrictions. If it is refused, the `/outlook/` page says so when
  you connect. Device-based sign-in policies can also mean a refresh from the server
  is refused and you reconnect more often, or that it does not work at all.
- **Not for accounts with a supported path.** Where a normal Graph app registration is
  available, use it instead.
