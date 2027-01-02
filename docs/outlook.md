# Outlook

Each stack can connect **one Outlook mailbox** for its agents: mail, calendar and
tasks, plus read-only access to shared mailboxes and, if the person turns them on, to the
SharePoint sites they list, to their Teams chats (one with people from outside the
organization only if they allow it) and to their Microsoft Planner plans. Agents can also write to the
person in Teams, if the person allows that. The person signs in to Outlook on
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
   the first attempt stops there, and **Sign-in hosts** opens on the page with that
   site's host as **refused**. If you recognise it, press **Allow** and sign in again.
   The same place lists the hosts you allowed, each with **Remove**. Allow only a host
   you know is your company's. A sign-in that works can refuse hosts too: **Sign-in
   hosts** then says how many there are to review, and you can leave them refused.
   You stay connected without signing in again: the service renews its access on its
   own while your Microsoft sign-in lasts. When Microsoft asks for your password or
   code again, agents are told Outlook isn't connected, and the page shows **Sign in
   again**.
4. **Choose what agents may do.** Under **Email** on the Outlook page, set a level for
   mail, calendar and tasks, and save:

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

**The other panels.** Below **Email** come **Screen mail before agents read it** ([Screening mail](#screening-mail)), [SharePoint](#sharepoint), [Teams chats](#teams-chats) and [Planner](#planner). They start collapsed; press a title to open one. A collapsed panel says how it stands, such as **Off** or **Connected, readonly**. It stands out when it needs you:

| It says | What to do |
|---|---|
| **On, not working** (screening) | open it to see why; until then agents get mail marked unscreened |
| **3 withheld** (screening) | look at them, and release what is harmless |
| **Sign-in needed** (SharePoint) | open it and sign in as it says |
| **1 site asked for** (SharePoint) | an agent asked for a site you didn't list: add it only if you know it |
| **No sites listed** (SharePoint) | agents can read nothing there: list the sites they may read |
| **Not connected** (Teams chats, Planner) | open it to see why and what to do |
| **Agents can't read** (Teams chats) | turn Teams off and connect it again |

Two more say that agents get less than the setting suggests, and don't stand out. **On, 12 unscreened** (screening): that many items reached agents unchecked in the last day, because the mail screen or its model could not judge them. **Connected, edit, no plans listed** (Planner): agents can read, but write in no plan until you list one.

An **(i)** on the page opens more about the setting next to it.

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

### SharePoint
Agents can also read pages and files on your company's SharePoint and on OneDrive, for example a document someone linked in an email. It is **off until you turn it on**, it is **read only**, and agents can read only the sites you list.

> **Not yet tried on a real company's SharePoint.** This was built and tested against a made-up one. Parts of it may not work with yours.

> **Ask your IT department first.** This uses your own sign-in, not an app your company approved, so its usual approval of apps doesn't see it. For a company account, get their agreement before you turn it on.

1. Under **SharePoint** on the Outlook page, choose **readonly**, open the site agents may read in your browser, and paste its address into **Your SharePoint address**. The page keeps the name there, such as `example.sharepoint.com`, and puts the site in the list below, such as `/sites/name`. Paste the addresses of more sites into the list, one per line. You can also type them: `/sites/name`, `/teams/name`, or a OneDrive as `/personal/name`. A link to a page or folder lists its **whole site**, and the page says so. A sharing link doesn't say which site it is, and a site of another company can't be listed. Press **Save SharePoint**. You can list at most 50. A site covers the sites below it, and an empty list means none.
2. The page connects SharePoint with the sign-in it already has, which takes up to a minute; reload to see how it ended. If Microsoft asks for you, press **Sign in to SharePoint**. SharePoint and OneDrive each show whether they are connected, and one can work without the other. A problem with SharePoint never disconnects your mail. If your company doesn't let you open its main SharePoint site, list a site you can open before you connect. If you leave a sign-in to SharePoint unfinished and close the page, it ends when your mail needs the sign-in browser.

It doesn't work for a company that opens SharePoint through Microsoft Defender for Cloud Apps (an address ending in `.mcas.ms`). The page then says so.

From then on, signing in to Outlook also connects SharePoint, right after your mailbox.

#### Opening documents
Give an agent a link, or let it find one in an email. It can open:
- the document's own address, and the one your browser shows while the document is open;
- links with `/:w:/r/`, `/:x:/r/` or the like in them.

It can't open a **sharing link** (with `/:w:/s/`, `/:x:/g/` or the like, and a code at the end), because opening one could change who has access. Open the document yourself and give the agent the address from your browser.

- **A site you didn't list.** The agent is refused and tells you which site it is. The page lists it under **Sites an agent asked for**, with **Add**. A link in anyone's email can make a site appear there, so add only one you know.
- **Pages** come as the text you would see, without text that is hidden. A long page comes in numbered parts, and the agent is told how many, and when the page changed in between. A page too long to read to its end says so.
- **Files** can be at most 8 MB. The agent saves a copy in its workspace; the original can't be changed from here.
- **Nothing checks the text inside a file** before an agent reads it, whether screening is on or off. A document can hold text written to mislead an agent, also in a place you wouldn't see it.
- **With screening on**, every part of a page an agent reads is checked like an email from a stranger. A flagged part is withheld, and listed under **Withheld from agents** as a SharePoint page, with its path. Names of sites, folders and files are not checked.

#### Finding documents
Agents can list your sites, a site's document libraries and a folder's files, and search by words in a name or text. A search covers only the sites you listed, and says nothing about matches anywhere else. Long lists are cut, and the agent is told.

A file in a **site below another site** may be answered as not found, because its path doesn't show which site it belongs to. It opens once the agent has listed that lower site's libraries, so tell it which site that is. A page of that lower site always opens, and so does the address your browser shows while the document is open there.

To stop, set SharePoint to **off** and save. This deletes the SharePoint sign-in from the server and keeps your address and list.

### Teams chats
Agents can also list, read and search your Teams chats: one-to-one, group and meeting chats. It is **off until you turn it on**, and then it is **read only**: agents can't react or delete, and can write only [to you](#messages-to-you), if you choose that. Once it is on, they can read every chat with people inside your organization, and a chat with anyone from outside only if you allow that chat.

> **Not yet tried as a whole on a real account.** How it connects, how it recognizes people from outside and the search were each tried on one. Whether reading a chat leaves its messages unread for you, and shows your colleagues nothing, still has to be checked.

> **Ask your IT department first.** This uses your own sign-in, not an app your company approved, so its usual approval of apps doesn't see it. For a company account, get their agreement before you turn it on.

1. Under **Teams chats** on the Outlook page, press **Connect Teams**. The page connects with the sign-in it already has, which takes up to a minute; reload to see how it ended. If it could not, the page says why, with **Try again** and **Sign in to Outlook and Teams**. A problem with Teams never disconnects your mail. **From then on agents can read every chat with colleagues, new ones included.** You approve nothing more.
2. To keep a chat from agents, or to allow one with people from outside, press **Choose chats**. The page lists your recent chats, 50 at a time, and says for each closed one why. Tick **Keep private** or **Let agents read this chat**, and press **Save**. It works from the next thing an agent asks, and you can change it at any time. You can keep at most 500 chats private, and allow at most 500.
3. To let agents write to you as well, choose **self-messages** under **What agents may do** and press **Save level** ([Messages to you](#messages-to-you)). Connecting always starts at **readonly**.

> **If you connected Teams before this version** and had not let agents read yet, they still can't. Press **Turn Teams off** and connect it again to let them.

#### Chats with people from outside
A chat with someone from outside your organization, guests included, is closed to agents until you allow that one chat. Many meeting chats are closed for this. The reason is that **nothing checks chats** for text written to mislead an agent, and in such a chat people you may hardly know write to your agent directly. Allow only chats with people you trust, and only when an agent needs them.

- **You allow the chat, not the people in it.** Whoever joins it later is covered too.
- **A chat of colleagues closes by itself** when someone from outside joins it, within a few minutes, until you allow it. Until then their messages aren't given.
- **A chat opens by itself** when the last person from outside leaves it. Tick **Keep private** if you don't want that; taking your permission back doesn't close a chat of colleagues.
- **Private wins:** a private chat is closed also when you allowed it, and marking it private takes the permission away.

People are recognized by the organization their account belongs to and by your company's directory. When that can't be told for someone, the chat counts as one with people from outside. So does a chat with someone from a sister company, whose outside account was added to yours. An outside account that your company gave an ordinary name in its directory could be missed.

#### What is left out
- **Chats you keep private,** and those with people from outside that you haven't allowed.
- **Channels** of a team.
- **Parts of a message:** forwarded messages, cards, pictures, posts by an app, and everything written by someone who isn't in the chat any more, colleagues included. The agent is told that there was one, not what it said. A deleted message shows only that it was deleted.

An agent isn't told that a chat was left out: a private chat looks to it like one that doesn't exist. A search says when it stopped early, though. If a word is in very many messages that are left out, an agent can tell that there are some, but not where or what they say.

#### Finding messages
An agent can list chats by a topic or a name, read one chat back from any date, and search all of them by words, by person and between two dates. The search is Microsoft's own, so it may not hold every old message. The agent is told which period was searched and when a search stopped early, and can read an old chat by its date instead. Searches may show in your own search history at Microsoft; this was not checked. A message over 12,000 characters is shortened, and the agent is told.

The service asks Microsoft slowly on purpose, at most once a second for one chat, so ten matches from the same chat take about ten seconds. When Microsoft still asks it to slow down, agents can't use Teams, or only not search it, until that wait is over, and are told how long it is. Your list of chats on the Outlook page can then say so too.

The link of a file in a chat opens only if its site is one you listed under [SharePoint](#sharepoint).

#### Messages to you
At **self-messages**, an agent can send you a message in Teams, in your own chat with yourself (Teams shows it with your name and "(You)"). It can write to nobody else. Use it for:

- **Alerts:** "Tell me in Teams when the report is ready."
- **Drafts:** "Write a reply to Hal and send it to me in Teams." You read it, change it, and copy it into the other chat yourself.

A message looks like this:

> *from Lucius:*
> Remember to buy the **milk**

- **Teams shows and keeps these messages as your own.** They come from your account. If your organization keeps or reviews Teams messages, it keeps these too, as written by you.
- **The first line says which agent wrote it,** by the name the agent gives itself. No agent can leave that line out, but nothing checks the name: one agent can use another's.
- **Treat it like a message from a stranger if it asks you to sign in, pay or open something.** An agent can be misled by what it read. A link always shows its whole address, and opens that address and no other.
- **Read a draft before you copy it.** It may rest on text from other people that nothing checked.
- **Agents can't read that chat,** so your own notes there stay yours. An agent can't check whether its message arrived either. When Microsoft gives no answer, it tells you so, and you can look.
- **Your chat shows as unread after a message, but don't count on a notification.** In one live test, the chat showed as unread and Teams gave no notification.
- **Simple styles only:** bold, italic, strikethrough, lists, quotes and code. There are no mentions, pictures or attachments. A text can have at most 8,000 characters; a longer one is refused, not shortened.

If the agent says that Teams didn't take the message and you have never written to yourself in Teams, send yourself one message there first and try again. Some accounts give no access to write; the page then says so, and agents can still read.

> **Tried with one plain message only.** In one live test it arrived in the account's own chat and nowhere else. Styles, several messages in a row and very long ones have not been tried live yet. Microsoft doesn't document this way of writing to yourself, so it can stop working without notice.

To stop, choose **readonly** and press **Save level**.

#### Good to know
- **Your colleagues aren't told** that agents can read what they write to you.
- **Nothing checks chats** for text written to mislead an agent, whether screening is on or off. That matters most in a chat with people from outside, but a colleague can paste text from outside, and a colleague's account can be taken over.
- **What an agent read stays in its conversation**, also after you mark the chat private.

To stop, press **Turn Teams off**. This deletes the Teams access from the server and keeps your choices of chats. When you connect again, agents can read again at once, with the same choices; you choose **self-messages** again if you want it. Signing in with another account turns Teams off and empties them.

### Planner
Agents can also work with your Microsoft Planner plans: read them, and, as far as you allow, add, change, assign and delete tasks in the plans you list. It is **off until you connect it**. Premium plans can't be used.

> **What an agent deletes or overwrites is gone.** Microsoft offers no way to recover a deleted task, and nothing here brings back a title, a description or a checklist an agent changed. Only `full` deletes.

> **Not yet tried on a real account.** Only that Outlook's sign-in opens Planner, and can create, change and delete a task, was tried, on one. Whether Microsoft tells people when an agent assigns, changes or deletes their task is not known yet.

> **Ask your IT department first.** This uses your own sign-in, not an app your company approved, so its usual approval of apps doesn't see it. For a company account, get their agreement before you turn it on.

1. Under **Planner** on the Outlook page, press **Connect Planner**. The page connects with the sign-in it already has, which takes up to a minute; reload to see how it ended. If it could not, the page says why, with **Try again** and **Sign in to Outlook and Planner**. A problem with Planner never disconnects your mail. No agent can read yet.
2. Choose a level and press **Save Planner**. From `readonly` on, agents read **every plan your account can open**, not only the ones you list.

The levels, each including the ones before it:

| Level | What it is for |
|---|---|
| off | nothing |
| readonly | read every plan your account can open, not only the ones you list: its buckets, tasks and their details |
| create | also add tasks, for nobody or for you; everyone in the plan sees them under your name |
| edit | also change tasks assigned only to you: title, bucket, dates, priority, progress, description and checklist. What an agent overwrites is gone |
| manage | also change anyone's tasks, so agents can overwrite your colleagues' too, assign them to people you list, and take anyone off a task |
| full | also delete any task, for good |

- **Your own task** is one with you as its only assignee, also when a colleague created it. A task assigned to nobody is not your own, so at `edit` an agent can't change one it just added for nobody. An agent is told of each task whether it is yours. If a colleague is added at the very moment an agent changes your task, the change can still go through.
- **Plans agents may write in** and **People agents may assign tasks to** limit the levels that write. **Choose plans** lets you tick your plans, at most 50, or add one by the address your browser shows while it is open. An empty list of plans means none, and an empty list of people means nobody but you: unlike mail's allowed recipients, where empty means no restriction.
- **What an agent writes shows to everyone in the plan, under your name.** It can't move a task to another plan, or add or change plans, buckets, links, labels or comments.
- **An agent may say that it doesn't know whether something was written.** When Microsoft gives no answer, the change is not sent again, so that no task is added twice; the agent looks in the plan first.
- **The list of plans an agent gets may be incomplete.** Microsoft may leave some out. A plan that is not in it can still be read by its id.
- **Nothing checks plans** for text written to mislead an agent, whether screening is on or off. Anyone who can write in one of your plans can put text in front of an agent.

To stop, press **Turn Planner off**. This deletes the access to Microsoft Graph from the server, unless Teams still uses it, and keeps both lists; you set the level again when you connect again. Signing in with another account turns Planner off and empties both lists.

### Disconnecting
To stop, **Disconnect** on the page, or turn the `lollo-outlook` profile off. Disconnecting ends a sign-in under way and deletes the kept sign-in, SharePoint's, Teams' and Planner's included.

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
- **SharePoint** needs nothing from you: no profile, no setting, and no other address or container. Each person turns it on for their own stack, and the page tells them to ask the IT department first. Agents learn to use it from the `using-sharepoint` skill, which `lolloctl skills all` installs (`apply` and `self-upgrade` run it). The Outlook service reads SharePoint directly, never through pipelock. With screening on, each part of a page an agent reads counts against Outlook's daily limit.
- **Teams chats** need nothing from you either, and no skill. The Outlook service asks Microsoft Graph (`graph.microsoft.com`) and Microsoft's search (`substrate.office.com`) directly, never through pipelock. Chats never go to the mail screen or its model.
- **Planner** needs nothing from you either, and no skill. The Outlook service asks Microsoft Graph directly, never through pipelock, and nothing of Planner goes to the mail screen or its model.
- **Data:** the sealed sign-in (Outlook's token and the sign-in browser's Microsoft cookies), SharePoint's own sealed cookies while it is on, the sealed Microsoft Graph token while Teams or Planner is on, the policy with the listed sites, the ids of the private chats and of the listed plans, and the people tasks may be assigned to, the sign-in hosts people allowed, and screening's settings, results and withheld items (with their senders and subjects, never their text) live in the Docker volume `lollo-<name>_outlook-data`, not under `stacks/<name>/`. `lolloctl backup` deliberately does **not** copy it: signing in again is cheap, and a backup should not carry a live mail credential. After a restore, the person signs in again, sets the policy again and turns screening on again. Signing in as another account deletes the first one's results, withheld items and releases.
- **The first `up` after the upgrade** from the earlier version, where people connected with a bookmark, makes `OUTLOOK_SIGNIN_SECRET`, starts the sign-in browser and recreates `lollo-outlook`. The connection from before reads as none: each person signs in once on the page. Their levels, recipients, shared mailboxes and screening settings stay as they were. The old bookmark does nothing any more; they can delete it.
- **Removal:** `lolloctl remove <name>` deletes the volume, so removing a stack deletes its Outlook session and policy.
- **Isolation:** the Outlook container has a read-only root filesystem, no capabilities, no host mounts, and only the stack's default network (to Microsoft), its internal `agents` network (where agents reach it) and the internal `outlook-signin` network, which it shares with the sign-in browser alone. Its volume is mounted by nothing else. The sign-in browser has no volume, the `outlook-signin` network only, Chromium's sandbox on and the browser engine's seccomp profile; its only way out is the Outlook service's proxy, which lets it reach port 443 of Microsoft's sign-in and Outlook hosts, the person's own two SharePoint hosts while they have SharePoint on, Microsoft Graph while they have Teams or Planner on, and the hosts people allowed, never a private address. With `lollo-pipelock`, agents' calls to the Outlook service bypass the proxy (`NO_PROXY`), and the service itself calls Microsoft directly, so pipelock never sees the token or the mail. `lolloctl check` refuses a stack where any of that is not true.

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
  its Outlook access and, while you have SharePoint, Teams or Planner on, to connect those.
- **SharePoint's read-only is ours, not Microsoft's.** With SharePoint on, the service
  also keeps SharePoint's own cookies, sealed the same way. They could do whatever you can
  do there, on every site you can open, writing and deleting included. The service only
  ever reads, and only the sites you listed; someone who took the cookies would not be
  held to that.
- **Teams' limits are ours too.** With Teams on, the service also keeps the token that
  Outlook's own page uses for Microsoft Graph, sealed the same way. It could do more than
  these levels allow: write to other people as you, for one. The service reads only the
  chats that aren't left out, and writes only to you, in your own chat, if you chose
  **self-messages**; someone who took the token would not be held to that. This way in uses
  no approval of an app, so whoever manages your account has to agree to it.
  Microsoft can end it at any time, without notice, and then only Teams stops.
- **Planner's limits are ours too.** Planner uses the same Microsoft Graph token as Teams,
  kept while either is on. It could do far more than read plans: change and delete tasks,
  files and groups, for example. The service reads plans and writes only tasks, in the plans
  you list and as far as your level; someone who took the token would not be held to that. Microsoft can end this way in at any time, without
  notice, and then only Planner and Teams stop.
- **Your company's approval of apps doesn't see this.** It acts as you in a browser, not
  as an app your IT department can allow, limit or withdraw. For a company account, get
  their agreement first. They can still end it, by signing you out everywhere or refusing
  sign-ins from a server.
- **Documents can mislead an agent.** Anyone who can edit a listed site, or a file on it,
  can write text for an agent to read. Pages are screened when screening is on; the text
  inside files never is. List only the sites an agent needs, and not one that outsiders
  can write to.
- **What an agent read, it has.** Agents have their own network access, so a listed site's
  content can leave through an agent that was misled. Taking a site off the list stops
  further reading, and brings nothing back.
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
  its name and type. Nor is the text inside a SharePoint file, or the name of one, or anything in a Teams chat or a Planner plan. Mail an agent read before you turned screening on, or marked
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
