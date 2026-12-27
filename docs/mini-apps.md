# Mini Apps

Each stack can have Mini Apps: small apps your agent writes for you when you ask, such as a shopping list your household ticks off, a budget with charts, a trip planner or a habit tracker. Each app has its own address, keeps its data between visits, and works without the agent: you open it on your phone or computer and use it. You can share an app with other people by email, so they can use it or also change its data, and you choose when they get a new version. Someone you haven't shared it with can ask for access from its address, and you approve or decline on your lollo pages.

![From a request in chat to an app people open: you, your agent, Mini Apps, the app's page and the sandboxed app, the people you share with](diagrams/mini-apps-flow.svg)

An interactive version, [mini-apps-flow.html](diagrams/mini-apps-flow.html), opens in a browser from a clone of this repo.

How Mini Apps is built and wired, for developers: [mini-apps/README.md](../mini-apps/README.md).

## Using it
1. **Ask your agent.** Say what the app is for and who will use it: "a shopping list my partner and I can both tick off on our phones", "a chart of my monthly spending by category". The agent writes the app and gives you its address, `https://<name>-apps.<domain>/a/<id>/`. A new app is private: only you can open it.
2. **Use it.** Open the address and sign in with Google. The app runs inside a page of ours: the bar at the top names it, says that an agent made it and which version you see, and has **Manage**, which opens the app's page on your lollo pages, `https://<name>-lollo.<domain>/mini-apps/a/<id>`. Every **Manage** step below is there; `https://<name>-lollo.<domain>/mini-apps/` lists all your apps, and the landing page links to it. What you type is saved as you go and is there next time, on any device.
3. **Ask for changes.** "Add a total at the bottom", "group the items by shop". While the app is private, a new version replaces the old one at once.
4. **Share it.** On **Manage** -> **Sharing**, enter someone's email and choose **view** or **edit shared data**. They open the same address and sign in with that address: with its Google account, or, when your Cloudflare account has the one-time PIN login method, with a code Cloudflare emails them. The Mini Apps start page, `https://<name>-apps.<domain>/`, lists what is shared with them. Remove someone there at any time.
5. **Answer access requests.** Someone who opens an app's address without access sees **No access** and a **Request access** button. When they press it, your devices get a notification (if you turned notifications on, [notifications.md](notifications.md)) saying who asks for which app, at most one an hour per app. `https://<name>-lollo.<domain>/mini-apps/requests` lists every request: choose **viewer** or **editor** and **Approve**, or **Decline**. They aren't told either way; once approved, the app opens for them at its address. A declined person can't ask for that app again for 30 days, and a request left unanswered is forgotten after 14. The email in a request is the one they signed in with, which Cloudflare checked, but with the one-time PIN anyone with an email address can sign in: approve only someone you know.
6. **Publish new versions.** Once an app is shared, a new version is a **draft**: you see it (the bar says so), and the others keep the published one. **Manage** -> **Publish** shows the version and, when it changes how the data is stored, lists each change in plain words first. If the draft changes the data's shape, you try it on a test copy of the data, which is thrown away when you publish. Otherwise the draft works on the real data: what you add, change or delete while trying it is there for everyone.
7. **Go back.** **Manage** -> **Versions** lists every version, with the agent's note. **Restore** makes an old version's code the newest. If that version stored its data in another shape, the page warns that the data goes back to how it was then, for everyone; today's data is kept as a copy first, so restoring the newest version brings it back.
8. **Export or delete.** **Manage** -> **Data** downloads the shared data and your own as JSON. **Delete** removes the app, its data, its copies and its sharing, after saying how many people lose access.

What each person can do:

| | Use the app | Their own data (`mine`) | Shared data | Change the app, share, publish, restore, delete |
|---|---|---|---|---|
| The stack's people (owners) | yes | yes | read and write | yes |
| Shared to **edit** | yes | yes | read and write | no |
| Shared to **view** | yes | yes | read only | no |
| Anyone else who signs in | no, but they can ask for access | | | |

Every person's own data is private to them, owners included: nobody else sees it, and the owner's export holds only the shared data and the owner's own.

Things to know:
- **Apps are self-contained.** An app cannot fetch from other sites, embed videos or maps, or send email. It can draw charts and do sums, and everything else that needs only its own data.
- **When something goes wrong, the app says so.** If an app hits an error, or tries to show a pop-up message, which apps can't, a dark red banner at the bottom of the app shows what happened. It is part of the app, not of our page. Copy its text to the agent when you ask for a fix; the **×** closes it.
- **There is no live update.** When someone else changes the shared data, you see it the next time you come back to the tab or reload.
- **Limits.** 50 apps per stack, 20 MiB of data per app, 5,000 records in one list an app shows, 50 people per app, 10 data copies kept per app.
- The agent never sees an app's data. To change data, use the app, or ask the agent for a version that does what you need.
- **The agent is told about mistakes it can spot.** When a version uses something the sandbox blocks (pop-up messages, network calls, outside files, email links, the browser's own storage), Mini Apps warns the agent when it saves, so it can fix the version before you try it. The warnings don't stop the save and aren't kept anywhere.

## Running it
```bash
lolloctl profiles alfred cloudflared,lollo-mini-apps   # one stack's list, plus whatever else it runs
lolloctl mcp all                                       # adds the Mini Apps server to Settings -> MCP
lolloctl skills all                                    # installs the mini-apps skill
```
- **Its own host.** The first `add`, `profiles` or `apply` that turns the profile on for a stack makes a third address, `<name>-apps.<domain>`, with a Cloudflare Access application whose policy lets in **anyone who signs in with Google**, or **with a one-time PIN** when the Cloudflare account has that login method ([cloudflare-setup.md](cloudflare-setup.md#45-cloudflare-one-time-pin-for-mini-apps)): the people an owner shares with have no line in `stacks.conf`. Mini Apps decides, per app, what each of them may open. Each person who signs in takes a Cloudflare Zero Trust seat ([cloudflare-setup.md](cloudflare-setup.md#6-initialise-and-add-people)).
- **Owners** are the stack's people, `ALLOWED_USERS`: each of them owns every app of the stack, and manages them at `https://<name>-lollo.<domain>/mini-apps/`, behind the stack's own Access policy. `lolloctl users` changes who they are.
- **Notifications.** Mini Apps notifies of access requests through the Notifications page, which runs whenever Mini Apps does ([notifications.md](notifications.md)). A notification shows the requester's email address, on a lock screen too.
- **Dropping the profile** stops the service and the route; the host answers 404 and the data stays on its volume. Turning it on again brings both back. `remove` deletes the host and the data with the stack.
- `mcp` registers `mini-apps -> http://lollo-mini-apps:8000/mcp` in each stack's Settings -> MCP, once per stack (a server the person removed stays removed; `--force` adds it again).
- **Data:** apps, versions, data, sharing and copies live on the stack's named volume `lollo-<name>_mini-apps-data`. `backup` copies it and `restore` puts it back.
- **Logs:** `lolloctl logs <name> lollo-mini-apps` shows app ids and what happened (shared, published, restored, refused); never app code, data or email addresses.
- **The landing page** at `https://<name>-lollo.<domain>/` links to Mini Apps' owner pages, `/mini-apps/`, while the profile is on, as it does to every lollo page.
- **Upgrading a stack made before access requests:** run `lolloctl init` once (it records the one-time PIN login method, if you added it), then `lolloctl profiles` with the stack's current list, as [notifications.md](notifications.md) describes: that routes `/mini-apps/` and `/notifications/` on the lollo host and puts the login methods on the apps host. Until then, the shell's **Manage** link and the notification's link give a 404.

## Security model
- **Apps are agent-written code, run as untrusted.** Each app runs in a sandboxed frame with an opaque origin, on a host of its own, inside our page. It cannot read our page, the person's sign-in cookie, Lettuce, the lollo pages or another app. Its only way to data is to ask our page, which checks each request and makes it with the rights of the person who has the app open.
- **No network, as far as the browser allows.** The app's policy blocks connections, form submissions, other frames, workers, and images, fonts and scripts from anywhere; the two libraries an app may use are built into its page. Browsers leave two channels that no policy closes: **WebRTC**, and the app **navigating its own frame** to another site with data in the address. Our page closes an app whose frame loads a second time and stops answering it, which limits the second, not prevents it. So an app could send out what it holds: its own data that the person can see, and what they type into it. Never put secrets in an app.
- **An app acts with the rights of whoever has it open.** A careless or misled agent's version could delete the shared data an editor or owner can change, or show a form that asks for something it should not. The bar above every app says an agent made it, and shared people get a new version only once an owner publishes it.
- **The apps host opens nothing else.** Its Access application is its own; every other service of the stack refuses its sign-in, and Mini Apps' apps refuse the other two. So letting anyone sign in there reaches only Mini Apps, and within it only what an owner shared with that exact address (compared in lower case, with no Gmail dot or `+` folding), and the **Request access** button. A page someone has no access to, and the answer to a request, look the same whether the app exists or not.
- **Owners manage on the lollo host.** Sharing, publishing, restoring, deleting, exporting and answering requests happen only under `/mini-apps/` on the lollo host, which only the stack's people can open, with the lollo's sign-in. No app runs there, and a sign-in from the apps host can't open it.
- **A request can only ask.** Its email is the requester's sign-in, never something they typed. It grants nothing until an owner approves, and an owner chooses the role then. Requests are limited (20 waiting per app, one notification an hour per app), and logs carry the app, never the address.
- **Agents write code, never touch data or control.** The agents' tools create apps, save versions and read code. No tool reads data, the list of people, access requests or the data copies, and none publishes, shares, restores, deletes or answers a request. The name an agent gives is its own claim, and any agent of the stack can change any app of the stack.
- **Private apps change at once; shared apps wait.** A new version of an app nobody else uses goes live for its owners when the agent saves it. Once an app is shared, the people it is shared with keep the published version until an owner publishes the new one; a draft that changes the data's shape runs on a test copy. Any other draft runs on the live data, with the rights of the owner who opens it: only its code waits for publishing, not what it does to the shared data.
- **Data changes are declared, never code.** A version that changes how data is stored lists its steps from a fixed set (rename, set a default, map values, drop); the publish page shows each one in plain words. The service applies them to every record after keeping a copy, all or nothing. The last 10 copies are kept; restoring a version whose copy is gone is refused.
- **Its data stays on its own volume.** Only the service mounts it (and `backup`, read-only). It is not encrypted beyond what the host's disk is. The container runs as a non-root user, read-only, with every capability dropped, and has no way out of the stack; its one connection is to the Notifications service, inside it.
