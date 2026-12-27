# Outlook

Each stack can connect **one Outlook mailbox** for its agents: mail, calendar and
tasks, plus read-only access to shared mailboxes. The person signs in to Outlook on
their Outlook page, in a browser that runs on the server and is shown on the page,
and decides there exactly how far agents may go — read only, organise, draft,
send — and who they may send to. It is opt-in, behind the `lollo-outlook` profile.

Unlike the Google Workspace integration, this needs **no app registration and no
admin consent**. It uses the token Outlook on the web itself uses, taken from that
sign-in, with the API Outlook on the web calls, **Outlook REST v2.0**. Microsoft
announced that API's retirement in 2024 and no longer supports it; it still answers
today, and when it stops, this stops. A tenant can also refuse a sign-in from a
server (see the security model). Where a normal Graph app registration is available,
prefer it.

![You sign in to Outlook on your page and set the limits; an agent's tool call reaches Microsoft only as far as they allow](diagrams/outlook-flow.svg)

An interactive version, [outlook-flow.html](diagrams/outlook-flow.html), opens in a browser from a clone of this repo.

How it is built and wired, for developers: [outlook/README.md](../outlook/README.md).

## Using it

1. **Open `https://<your lollo>/outlook/`** and sign in as usual; `<your lollo>`
   is your stack's lollo address, `<name>-lollo.<domain>`.
2. **Sign in to Outlook.** Press **Sign in to Outlook**. A picture of Microsoft's
   sign-in page appears: click in it and type as you would in your own browser, your
   address, your password, and your code or approval if your account asks for one.
   On a phone, or to paste from a password manager, use the **Type here** field
   under the picture. **Check the address shown above the picture before you type a
   password**: it should be Microsoft's (`login.microsoftonline.com`) or your
   company's own sign-in site. Press **Esc** to leave the picture with the keyboard.
   When Outlook has loaded, the picture closes and the page says **Connected as**
   your address. **Cancel** stops a sign-in; after 10 minutes it stops by itself.
3. **If your company signs you in on its own site** (a page that isn't Microsoft's),
   the first attempt stops there, and the page lists that site's host as **refused**.
   If you recognise it, press **Allow** and sign in again. The page lists the hosts you
   allowed, each with **Remove**. Allow only a host you know is your company's.
   You stay connected without signing in again: the service renews its access on its
   own while your Microsoft sign-in lasts. When Microsoft asks for your password or
   code again, agents are told Outlook isn't connected, and the page shows **Sign in
   again**.
4. **Choose what agents may do.** On the Outlook page, set a level per service and
   save:

   | Service | Levels (least to most) |
   |---|---|
   | Mail | off · readonly · drafts (write drafts, replies and forwards, unsent) · organize (move, mark read, flag, categories) · send (send a draft) · full (nothing more than send today) |
   | Calendar | off · readonly · **self-events** (block your own time, no invitations) · full (invitations, RSVPs) |
   | Tasks | off · readonly · manage |

   - **self-events** lets an agent create or change events on *your* calendar with
     no attendees, so it can hold time but cannot invite anyone. Inviting needs
     **full**.
   - **organize** comes after **drafts**: a draft stays where you can see it, in
     Drafts, but organize lets an agent move mail to a folder you don't check, or to
     Deleted Items.
   - **Allowed recipients:** one address or `@domain` per line. Agents may only send
     to, or invite, these (your own address is always allowed). An event with anyone
     else in it can't be changed or deleted by an agent, because Outlook may write to
     them. Leave empty for no restriction.
   - **Shared mailboxes:** one address per line. Agents may *read* these mailboxes
     and never write to them.

**What agents get of a message, event or task** is the text you would see when you open it. Text the sender hid is left out: white on white, a size of zero, comments, the description of an image. Text quoted from earlier mail and a forwarded message come apart from what the sender wrote. A very long part (over 12,000 characters) keeps its start and its end; the middle is left out, and the agent is told.

**Listing mail.** An agent lists a folder newest first, or searches the mailbox, up to 30 messages at a time, and can go on page by page for more. The list shows the first 3 people a message went to and how many more there are; the agent sees all of them when it reads the message. Calendar lists do the same with a meeting's attendees. An agent sees only the folders at the top level of the mailbox: it can't list a folder inside another one, or move mail to it, but a search also finds the mail in it. It can also list only what was received between two dates, so it can reach mail from weeks back. A search ends where Outlook stops giving results, which may be before everything that matches. An agent has an hour to ask for the next page; after you sign in again, disconnect or turn screening on or off, it starts the list or search again. With screening on, a longer list or search sends more emails to the model, and part of it may come back `pending` ([Screening mail](#screening-mail)).

**Reminders.** An agent sees the reminder of each event, and can set one, from 0 minutes to 4 weeks before the start, or turn it off. On an event without attendees, **self-events** is enough. On a meeting, any change needs **full**, even of the reminder alone. The alert shows where Outlook shows it, on your computer or phone; Lollo sends no notification of its own. An event an agent creates without naming a reminder gets your Outlook default.

### Screening mail
An email can be written to steer an agent that reads it. With **Screen mail before agents read it** on (it is off until you turn it on), each email and invitation an agent lists, searches or reads is first checked for that, and one that looks like an attack is **withheld**: the agent learns who sent it and what kind of thing was found, and gets no subject, text or attachment. It is detection, not a guarantee ([Security model](#security-model)).

- **What is withheld:** flagged mail and invitations from anyone you don't trust. An email from a stranger in which nothing was found is delivered. An email whose sender's address or reply-to address can't be read is withheld too, whatever its text says.
- **Withheld from agents**, on the page, lists each one with its sender, its subject and what was found. Nothing is moved or changed in Outlook, so you can look at it there. **Release to agents** lets agents read that one item; another email from the same sender is checked again. An item leaves the list 30 days after an agent last met it, and comes back if one meets it again.
- **Turning it off** stops checks that are still waiting, and agents get all mail again.
- **Trusted senders:** full addresses, one per line, never a whole domain. Their flagged mail is delivered, with what was found. An address counts only when Microsoft's own check of the sender passed. Your own address is always trusted, so you can forward a suspicious email to yourself and ask an agent about it. An invitation's organizer is never trusted, because an invitation carries no such check.
- **Invitations** are checked like mail, their location included. Events you made yourself are not checked. Free time shows when you are busy, without the subject of an event someone else organizes.
- **Tasks made from flagged emails** are listed without their title and text, because the title is the email's subject. The agent has to read the email itself, which is checked. Other tasks are not checked.
- **A long list takes longer.** An email not yet checked after about a minute is listed as `pending`, without its subject; listing again a little later shows it. A list of up to 30 can send up to 30 emails to the model, which counts against its daily limit, and so does every further page: an agent that reads a long folder or search to its end can use up much of it. Once that limit is used up, new mail reaches agents `unscreened` until the next day: if people ask agents to read far back or through long searches, set the limit higher ([Running it](#running-it)).
- **When the check fails** (the mail screen or its model is down, slow or over its daily limit), agents get the mail marked `unscreened`, and the page says how many in the last day. If a fixed check had already found something, a stranger's email is still withheld, and an email withheld earlier stays withheld.

To stop, **Disconnect** on the page, or turn the `lollo-outlook` profile off. Disconnecting ends a sign-in under way and deletes the kept sign-in.

## Running it
- **Turn it on:**
  ```bash
  lolloctl profiles <current list>,lollo-outlook      # e.g. cloudflared,search,lollo-outlook
  ```
  This routes `https://<lollo>/outlook/` (and the lollo's home page) to the Outlook service on every stack, on the stack's lollo address and its own Access application, then starts two containers per stack: `lollo-outlook`, and `lollo-outlook-signin`, the browser people sign in with (Chromium's headless shell, about 500 MB; Chromium runs in it only while someone signs in or the service renews its access). Each stack gets, once, its own `OUTLOOK_SECRET` in `stack.env` (the key that seals the stored sign-in) and `OUTLOOK_SIGNIN_SECRET` (which only those two containers know). There is no Microsoft-side setup and no redirect URI to register. The sign-in browser needs Chromium's sandbox, as the agents' browser does ([browser.md](browser.md#running-it)): on a host where it can't start, the sign-in browser stops (`lolloctl compose <name> logs lollo-outlook-signin` says "Chromium's sandbox failed"), and **Sign in to Outlook** on the page answers that the sign-in browser isn't running. Dropping `lollo-outlook` from the list removes the route and the container, and leaves the data where it is.
- **Register it with the agents:**
  ```bash
  lolloctl mcp all      # adds outlook (and the other lollo servers that are on) to each Settings -> MCP
  ```
  `add` does this for a new stack, and `profiles` prints, for each stack, whether it is registered or the entry to add by hand. `mcp` adds `{"name": "outlook", "transport": "http", "url": "http://lollo-outlook:8000/mcp"}` once per stack (`OUTLOOK_MCP_REGISTERED` in `stack.env`), so a person who removes it keeps it removed; `mcp <name> --force` adds it again. An HTTP entry with that exact URL counts as Outlook whatever its name; a different server named `outlook` is left alone, and nothing is added (it says so). It then restarts the stack's BFF alone so agents see it. With `lollo-outlook` dropped from the list, `up` and `profiles` remove the entry they registered; if that fails, the next `up` or `profiles` retries it.
- **Mail screening** needs a model you choose; until you set one, people can't turn screening on. The profile also starts `lollo-mail-screen`, the one Gmail triggers uses, one per stack. Set `MAIL_SCREEN_URL`, `MAIL_SCREEN_MODEL`, the key and the daily limit as [Gmail triggers' guide](gmail-triggers.md#running-it) says; the limit counts Outlook and Gmail triggers apart. Every email and invitation an agent lists or reads then goes to that model, once for the same content: choose a provider you trust with that mail, or a model server on this host. The first `up` after the upgrade makes `SCREEN_TOKEN_OUTLOOK` in `stack.env` and recreates `lollo-outlook` and `lollo-mail-screen` once. Neither service logs a sender, a subject or text.
- **Data:** the sealed sign-in (Outlook's token and the sign-in browser's Microsoft cookies), the policy, the sign-in hosts people allowed, and screening's settings, results and withheld items (with their senders and subjects, never their text) live in the Docker volume `lollo-<name>_outlook-data`, not under `stacks/<name>/`. `lolloctl backup` deliberately does **not** copy it: signing in again is cheap, and a backup should not carry a live mail credential. After a restore, the person signs in again, sets the policy again and turns screening on again. Signing in as another account deletes the first one's results, withheld items and releases.
- **The first `up` after the upgrade** from the earlier version, where people connected with a bookmark, makes `OUTLOOK_SIGNIN_SECRET`, starts the sign-in browser and recreates `lollo-outlook`. The connection from before reads as none: each person signs in once on the page. Their levels, recipients, shared mailboxes and screening settings stay as they were. The old bookmark does nothing any more; they can delete it.
- **Removal:** `lolloctl remove <name>` deletes the volume, so removing a stack deletes its Outlook session and policy.
- **Isolation:** the Outlook container has a read-only root filesystem, no capabilities, no host mounts, and only the stack's default network (to Microsoft), its internal `agents` network (where agents reach it) and the internal `outlook-signin` network, which it shares with the sign-in browser alone. Its volume is mounted by nothing else. The sign-in browser has no volume, the `outlook-signin` network only, Chromium's sandbox on and the browser engine's seccomp profile; its only way out is the Outlook service's proxy, which lets it reach port 443 of Microsoft's sign-in and Outlook hosts and the hosts people allowed, never a private address. With `lollo-pipelock`, agents' calls to the Outlook service bypass the proxy (`NO_PROXY`), and the service itself calls Microsoft directly, so pipelock never sees the token or the mail. `lolloctl check` refuses a stack where any of that is not true.

## Security model
What the Outlook connection protects, and what it does not.


- **The token stays in the sidecar.** Agents get MCP tools only; the token and the
  kept sign-in never reach them, and no tool shows or changes the sign-in or its hosts.
  They are sealed with `OUTLOOK_SECRET` (held only in the sidecar's environment,
  never on the data volume) on a volume no other service mounts — `lolloctl check`
  refuses a stack where one does.
- **The kept sign-in is more than Outlook.** To renew access without you, the service
  keeps the sign-in browser's Microsoft cookies. Like a browser where you stay signed
  in, they can sign in to your other Microsoft 365 apps (Teams, OneDrive, SharePoint)
  as you, for as long as Microsoft accepts them. The service uses them only to renew
  its Outlook access.
- **Sealing is not encryption against the admin.** It stops a copy of the volume from
  being read. Someone holding both the volume and the stack's `stack.env`, the server's
  admin for one, can unseal it.
- **Your password goes through the server.** You type it into a browser that runs on
  your Lettuce's server and is shown to you; your keys and text travel through your
  Outlook page to it, and are never logged or kept. Trust that server as you trust the
  admin. Check the address above the picture: the sign-in browser can reach only
  Microsoft's hosts and the ones you allowed, so allow only a host you know.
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
- **An API Microsoft retired, and a sign-in a tenant can refuse.** Outlook REST v2.0
  is the API Outlook on the web itself calls; Microsoft announced its retirement and no
  longer supports it, so it may stop at any time, and then this stops. Your tenant can
  also refuse a sign-in from a server: Conditional Access rules for compliant devices
  or locations, or token protection, can refuse it outright, or make Microsoft ask you
  to sign in again more often. The page then says so. When Microsoft or your network is
  only slow or away, the sign-in is kept, and it is tried again after 5 minutes.
- **Not for accounts with a supported path.** Where a normal Graph app registration is
  available, use it instead.
