# Your stack

This page is for you if someone runs Lollo Rozzo and has given you a stack: your own AI agents, with memory, that learn and improve over time. It covers what you get, how to sign in and where to start. Whoever runs the server is called the *admin* below.

## What you get
- **Your own agents**, on a private agent server: [Letta Code](https://github.com/letta-ai/letta-code) agents with their own memory, conversations, workspaces and secrets. They remember what you tell them and improve over time by rewriting their own memory and skills. Nobody else's agents can reach yours, and yours can't reach theirs.
- **Lettuce**, the web app for talking to your agents, at `https://<name>.<domain>`. It is a PWA: on a phone, add it to the Home Screen.
- **Your lollo**, the extras' pages, at `https://<name>-lollo.<domain>/`, when the admin has turned on any of them. Its home page links to each one that is on:

  | Page | What it does | Guide |
  |---|---|---|
  | Vault, `/vault/` | Keeps your logins, cards, identities, notes and SSH keys encrypted with your own passphrase (you can import them from Bitwarden). Agents ask to use one, and you approve each request, unless you let an everyday detail such as an address be used without asking. By default agents fill the values in without reading them. | [Using the vault](vault.md#using-it) |
  | Gmail triggers, `/gmail-triggers/` | Rules such as "when an email arrives in label X, ask agent Y to do Z". | [Using Gmail triggers](gmail-triggers.md#using-it) |
  | News Radar, `/news-radar/` | What your agents keep an eye on for you (films, concerts, news on a topic) and when they report; ask an agent to set one up. | [Using News Radar](news-radar.md#using-it) |
  | Code editor, `/code-server/` | VS Code in the browser on your agents' workspaces, with a terminal that has the agents' tools. | [Using the code editor](code-server.md#using-it) |
  | Outlook, `/outlook/` | Your Outlook mail, calendar and tasks for your agents, as far as you allow: you sign in to Outlook once, on the page, and choose what agents may read, write and send, and to whom. You can also let them read the SharePoint sites you list and your Teams chats with colleagues, write to you in Teams, and work with your Microsoft Planner plans. | [Using Outlook](outlook.md#using-it) |
  | Browser, `/browser/` | The browser your agents use to sign in, fill in forms and get orders ready: watch it live, take over a tab when a CAPTCHA or a payment needs you, answer their hand-offs, and choose which sites stay signed in and where agents may finish a checkout. | [Using the browser](browser.md#using-it) |
  | Notifications, `/notifications/` | With the vault, the browser, Gmail triggers or News Radar on: turns on notifications for every lollo page on the device in use, and lists your devices. | [Notifications](notifications.md) |

  With Mini Apps on, your apps have an address of their own, `https://<name>-apps.<domain>/`: small apps your agents write for you when you ask (a shopping list, a budget with charts), which you use without the agent and can share with anyone who has a Google account. The lollo's home page links to it. [Using Mini Apps](mini-apps.md#using-it)

  Two more features have no page: your agents may have Office and PDF tools ([document tools](doc-tools.md#using-it)), and everything they send out may go through a proxy that records where it went and refuses a few kinds of places, but still lets any public site through ([egress proxy](egress-firewall.md)). Ask your admin which are on.

The admin tells you your exact addresses (`<name>` and `<domain>` above).

## Signing in
Open your Lettuce address and sign in with the Google account the admin allowed. The lollo uses the same sign-in. You are signed in to each address separately, so the lollo, and Mini Apps, may ask once more.

If Cloudflare says you may not sign in, or Lettuce says forbidden or unknown user, your email is not on the stack's list yet: ask the admin.

## First steps
1. **Connect a model provider:** in Lettuce, **Settings -> Providers & models**. Your own API key keeps your spending separate from everyone else's. Provider keys stay in your stack, on the server.
2. **Create an agent** from the sidebar.
3. **Optionally connect Google** (Gmail, Calendar, Tasks, Contacts) in **Settings -> Google**, if the admin turned it on. The admin gives you the client ID and secret; start with low access levels. Details: [google-setup.md](google-setup.md#5-each-person-connect-in-lettuce).
4. **Turn on notifications** on each device you use, in two places: in Lettuce, for your agents' messages, and, if the vault or the browser is on, on your lollo's **Notifications** page (`/notifications/`, linked from the lollo's home page), once per device for every lollo page. On an iPhone, notifications reach only apps on the Home Screen: first add your lollo to the Home Screen (Share -> Add to Home Screen, from any lollo page except the code editor; it is one app, "Lollo"), open it from there, then turn them on. Details: [notifications](notifications.md).

## Good to know
- **Your agents are powerful inside your stack.** They run commands as root on the server, and can read everything in your stack: every agent's memory and workspace, and your provider keys. Only the vault keeps secrets from them: an agent gets a private value only when you approve, or when you let that detail be used without asking.
- **Whatever you share with an agent goes to your AI provider** and is stored in the conversation on the server.
- **A site you keep signed in on the browser page is open to every agent of your stack**, without asking you or the vault. Don't keep a shop signed in where a card is saved; the [browser guide](browser.md#security-model) says why.
- **In the code editor, never choose "Trust"** for a folder. Agents write those folders, and trusting one would let what they wrote run in your browser, on the same address as your vault. The [code editor guide](code-server.md#using-it) explains why.
- **Archive conversations you are done with; don't delete them** for now. In this version of Lettuce, deleting one can later erase a newer conversation too. Archived ones stay under **Show archived**.
- **Your data is only as private as the server.** The admin (anyone with root on it) can read your stack. The vault is encrypted on disk with your passphrase, which nobody can recover for you; while it is unlocked, someone with root on the server could still read it ([what the vault protects](vault.md#security-model)).
